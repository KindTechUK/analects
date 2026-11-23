"""Review: what a session staged, entity by entity, and what it would change.

`analects review` is the last thing between an agent's writes and the graph, so it has
to answer three questions without being read twice:

  what is this about   rows are grouped under the entity they concern, not listed
                       in the order they happened to be written
  what would it change each claim is shown against the value we already hold —
                       `it_power_mw: 421 MW -> 946 MW`, or "(corroborates)" when
                       it agrees
  what needs me        each row carries its verdict and, when it waits, the
                       reason (D33)

The same structure answers "what did this session change" once the work has been
merged, which is what `analects review --changeset <id> --diff` prints (D33c).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..packs.loader import Schema
from .config import Config, load_config
from .policy import WAITING_ON_ENTITY, Verdict, decide, held_reasons, why_held
from .store import STAGED_TABLES, Row, Store
from .values import render_value


@dataclass
class Item:
    table: str
    row: Row
    verdict: Verdict | None = None

    @property
    def action(self) -> str:
        return self.verdict.action if self.verdict else "auto"


@dataclass
class Group:
    """Everything one changeset says about one entity."""

    entity_id: str | None
    name: str
    type_name: str | None
    is_new: bool
    items: list[Item] = field(default_factory=list)
    duplicates: list[Any] = field(default_factory=list)

    @property
    def waiting(self) -> list[Item]:
        return [i for i in self.items if i.action != "auto"]


@dataclass
class ChangesetReview:
    changeset_id: str
    label: str | None
    opened_at: str | None
    groups: list[Group]
    loose: list[Item]
    verdicts: dict[str, Verdict]
    owner: dict[str, Any] | None = None     # contributor, agent, mode (D47b)

    @property
    def by(self) -> str | None:
        """`ada/tdlr (assisted)`, or None for work staged before slice 21."""
        return owner_label(self.owner)

    @property
    def items(self) -> list[Item]:
        return [i for g in self.groups for i in g.items] + self.loose

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.items:
            out[item.table] = out.get(item.table, 0) + 1
        return out

    def waiting(self) -> list[Item]:
        return [i for i in self.items if i.action != "auto"]

    def json(self) -> dict[str, Any]:
        return {
            "changeset": self.changeset_id, "label": self.label,
            "by": self.owner, "opened_at": self.opened_at, "counts": self.counts(),
            "held": len(self.waiting()),
            "reasons": held_reasons(self.verdicts),
            "entities": [
                {"id": g.entity_id, "name": g.name, "type": g.type_name,
                 "new": g.is_new,
                 "rows": [{"id": i.row.id, "table": i.table,
                           **(i.verdict.json() if i.verdict else {})}
                          for i in g.items]}
                for g in self.groups],
            "loose": [{"id": i.row.id, "table": i.table,
                       **(i.verdict.json() if i.verdict else {})}
                      for i in self.loose],
        }


# -------------------------------------------------------------------- build


def _entity_of(table: str, row: Row) -> str | None:
    if table == "entities":
        return row.id
    if table in ("claims", "truths", "questions", "deferred"):
        return row.get("entity_id")
    if table == "decisions":
        # a revert names a changeset, not an entity (D49e)
        return None if row.get("kind") == "revert" else row.get("a_id")
    return None


def owner_label(owner: dict[str, Any] | None) -> str | None:
    if not owner or not owner.get("contributor"):
        return None
    who = owner["contributor"] + (f"/{owner['agent']}" if owner.get("agent") else "")
    return f"{who} ({owner['mode']})" if owner.get("mode") else who


def changeset_owner(cs: Row | None) -> dict[str, Any] | None:
    if cs is None or not cs.get("contributor"):
        return None
    return {"contributor": cs.contributor, "agent": cs.get("agent"),
            "mode": cs.get("mode"), "scope": cs.get("scope")}


def build_review(store: Store, schema: Schema,
                 changeset_id: str | list[str] | None = None, *,
                 cfg: Config | None = None,
                 merged: bool = False) -> list[ChangesetReview]:
    """Group staged work by changeset, then by entity.

    With `merged`, reads rows that have already landed instead — the same view,
    answering "what did this session change" after the fact (D33c). A list of
    changesets is one contributor's work (`analects review --from`, D47b).
    """
    cfg = cfg or load_config()
    if merged and changeset_id is None:
        # "what did this session change" means the last one, not all of history
        latest = store.query("SELECT id FROM changesets ORDER BY opened_at DESC LIMIT 1")
        changeset_id = latest[0].id if latest else None
    rows = _rows(store, changeset_id, merged)

    out: list[ChangesetReview] = []
    for cs_id, tables in rows.items():
        verdicts = {} if merged else decide(store, schema, tables, cfg)
        groups: dict[str, Group] = {}
        loose: list[Item] = []
        event_owner: dict[str, set[str]] = {}

        for claim in tables.get("claims", []):
            event_owner.setdefault(claim.event_id, set()).add(claim.entity_id)

        for table in STAGED_TABLES:
            for row in tables.get(table, []):
                item = Item(table, row, verdicts.get(row.id))
                entity_id = _entity_of(table, row)
                if table == "events":
                    owners = event_owner.get(row.id, set())
                    entity_id = next(iter(owners)) if len(owners) == 1 else None
                if entity_id is None:
                    loose.append(item)
                    continue
                group = groups.get(entity_id)
                if group is None:
                    group = groups[entity_id] = _group(store, schema, entity_id, tables)
                group.items.append(item)

        cs = store.get("changesets", cs_id)
        ordered = sorted(groups.values(), key=lambda g: (not g.waiting, g.name))
        out.append(ChangesetReview(cs_id, cs.label if cs else None,
                                   cs.opened_at if cs else None,
                                   ordered, loose, verdicts, changeset_owner(cs)))
    return out


def _rows(store: Store, changeset_id: str | list[str] | None,
          merged: bool) -> dict[str, dict[str, list[Row]]]:
    by_cs: dict[str, dict[str, list[Row]]] = {}
    ids = [changeset_id] if isinstance(changeset_id, str) else changeset_id
    for table in STAGED_TABLES:
        sql = f"SELECT * FROM {table} WHERE status=?"
        params: list[Any] = ["merged" if merged else "staged"]
        if ids is not None:
            sql += f" AND changeset_id IN ({','.join('?' for _ in ids) or 'NULL'})"
            params.extend(ids)
        for row in store.query(sql + " ORDER BY created_at", params):
            by_cs.setdefault(row.changeset_id, {}).setdefault(table, []).append(row)
    return by_cs


def _group(store: Store, schema: Schema, entity_id: str,
           tables: dict[str, list[Row]]) -> Group:
    from .relations import entity_label
    entity = store.get("entities", entity_id)
    is_new = any(r.id == entity_id for r in tables.get("entities", []))
    if entity is None:
        return Group(entity_id, entity_id, None, is_new)
    name = entity_label(store, entity_id, schema)
    if name == entity_id:            # a staged entity whose name is also staged
        for claim in tables.get("claims", []):
            if claim.entity_id == entity_id and claim.property in \
                    schema.entity(entity.type).identity.name_fields:
                name = render_value(json.loads(claim.value))
                break
    return Group(entity_id, name, entity.type, is_new)


def flag_duplicates(store: Store, schema: Schema,
                    review: ChangesetReview) -> None:
    """Mark staged entities that look like something we already hold.

    Creation already ran the resolver (hard rule 5), so anything here appeared
    only after the changeset had grown — most often a second new entity in the
    same batch (D33c).
    """
    from .resolve import entity_record, find_record
    for group in review.groups:
        if not group.is_new or not group.entity_id or not group.type_name:
            continue
        record = entity_record(store, schema, group.entity_id)
        if not record.names and not record.ids:
            continue
        # a not-same staged with the entity is the agent's word; the pair still
        # goes to a person until that decision is merged (D33c, D53)
        result = find_record(store, schema, record, group.type_name,
                             exclude={group.entity_id}, settled=True)
        group.duplicates = [c for c in result.strong
                            if c.entity_id != group.entity_id]
        if group.duplicates:
            for item in group.items:
                if item.table == "entities" and item.verdict:
                    item.verdict.action = "confirm"
                    item.verdict.reasons.append(
                        "looks like " + "; ".join(
                            f"{c.name!r} ({c.entity_id})" for c in group.duplicates))


# ------------------------------------------------------------------- render


def render_review(store: Store, reviews: list[ChangesetReview], *,
                  verbose: bool = False, merged: bool = False) -> str:
    if not reviews:
        return "nothing staged." if not merged else "nothing merged in that changeset."
    lines: list[str] = []
    for review in reviews:
        counts = ", ".join(f"{n} {t}" for t, n in review.counts().items())
        label = f"  \u201c{review.label}\u201d" if review.label else ""
        waiting = review.waiting()
        by = f"  {review.by}" if review.by else ""
        head = f"{review.changeset_id}{by}{label}  ({counts})"
        if not merged:
            head += f"  \u2014 {len(waiting)} waiting" if waiting else "  \u2014 all clear"
        lines.append(head)
        if not merged:
            from .heads import since_base
            touched = {g.entity_id for g in review.groups if g.entity_id}
            news = since_base(store, review.changeset_id, touched)
            if news:
                lines.append(f"  ! staged against an older head: {len(news)} bundle(s) "
                             "since touch the same entities, which its writer had not "
                             "seen — " + ", ".join(f"{n['by']}'s {n['changeset']}"
                                                  for n in news))
        for group in review.groups:
            lines.extend(_group_lines(store, group, verbose, merged))
        if review.loose:
            lines.append("  (not tied to one entity)")
            for item in review.loose:
                lines.extend(_item_lines(store, item, verbose, merged))
        lines.append("")

    if merged:
        return "\n".join(lines).rstrip()
    total_waiting = sum(len(r.waiting()) for r in reviews)
    if total_waiting:
        lines.append(f"{total_waiting} row(s) wait for you. `analects merge --all` applies "
                     f"everything that does not, `analects merge <id>` lands one you have "
                     f"looked at, `analects reject <id> --why \"...\"` drops it.")
    else:
        lines.append("nothing needs you. `analects merge --all` applies it.")
    return "\n".join(lines)


def _group_lines(store: Store, group: Group, verbose: bool,
                 merged: bool) -> list[str]:
    """One entity: what it is, then only what is worth a line of its own.

    A new entity's own fields ARE the entity, so they are shown on its line and
    not again below it. Evidence is counted, not listed — twelve rows of one CSV
    is one fact about where this came from. What is left is the part a person is
    actually being asked about (D33c).
    """
    lines = [f"  {group.name}"
             + (f"  [new {group.type_name}]" if group.is_new
                else f"  [{group.type_name}]")]
    for c in group.duplicates:
        lines.append(f"    \u26a0 may already be {c.name!r} ({c.entity_id}) "
                     f"\u2014 {c.status} on {c.layer}")

    entity_item = next((i for i in group.items if i.table == "entities"), None)
    own_fields: set[str] = set()
    if entity_item is not None:
        lines.extend(_item_lines(store, entity_item, verbose, merged))
        own_fields = _fields_on(store, group, entity_item.row.created_at)

    events = [i for i in group.items if i.table == "events"]
    shown_events = [i for i in events if verbose or i.action != "auto"]
    for item in shown_events:
        lines.extend(_item_lines(store, item, verbose, merged))
    silent = [i for i in events if i not in shown_events]
    if silent:
        domains = sorted({_domain(store, i.row) for i in silent})
        checked = all(i.row.quote_verified for i in silent)
        lines.append(f"      {len(silent)} event(s) from {', '.join(domains)}"
                     + ("" if merged else
                        "  \u2014 every quote checked" if checked else ""))

    claims = [i for i in group.items
              if i.table == "claims" and i.row.id not in own_fields]
    changed = [i for i in claims if i.verdict and i.verdict.diff
               and "corroborates" not in i.verdict.diff]
    corroborating = [i for i in claims if i.verdict and i.verdict.diff
                     and "corroborates" in i.verdict.diff]
    plain = [i for i in claims if i not in changed and i not in corroborating]

    for item in _one_per_change(changed) if not verbose else claims:
        lines.extend(_item_lines(store, item, verbose, merged))
    if corroborating and not verbose:
        lines.append(f"      {len(corroborating)} value(s) confirmed as they stand")
    if plain and not verbose:
        held = [i for i in plain if i.action != "auto"]
        # claims held only because their entity is — one fact, one line (D33d)
        with_entity = [i for i in held if i.verdict
                       and i.verdict.reasons == [WAITING_ON_ENTITY]]
        for item in held:
            if item not in with_entity:
                lines.extend(_item_lines(store, item, verbose, merged))
        if with_entity:
            props = sorted({i.row.property for i in with_entity})
            lines.append(f"    ? {len(with_entity)} claim(s) that describe it, "
                         f"waiting with it: {', '.join(props[:6])}"
                         + (" \u2026" if len(props) > 6 else ""))
        rest = len(plain) - len(held)
        if rest:
            props = sorted({i.row.property for i in plain})
            lines.append(f"      {rest} claim(s) across {len(props)} propert"
                         f"{'y' if len(props) == 1 else 'ies'}: "
                         f"{', '.join(props[:6])}"
                         + (" \u2026" if len(props) > 6 else ""))

    for item in group.items:
        if item.table in ("truths", "questions", "deferred", "decisions", "closures"):
            lines.extend(_item_lines(store, item, verbose, merged))
    return lines


def _one_per_change(items: list[Item]) -> list[Item]:
    """Two sources proposing the same change are one question, not two (D33c)."""
    order: list[Item] = []
    counts: dict[str, int] = {}
    first: dict[str, Item] = {}
    for item in items:
        key = (item.verdict.diff if item.verdict else None) or item.row.id
        counts[key] = counts.get(key, 0) + 1
        if key not in first:
            first[key] = item
            order.append(item)
    for key, item in first.items():
        if counts[key] > 1 and item.verdict:
            item.verdict.diff = f"{key}  ({counts[key]} sources say so)"
    return order


def _fields_on(store: Store, group: Group, created_at: str) -> set[str]:
    """The claims that are the new entity's own fields, written with it."""
    if not group.is_new:
        return set()
    return {i.row.id for i in group.items
            if i.table == "claims" and i.row.created_at >= created_at
            and i.row.get("valid_from") is None and i.row.kind == "stated"
            and not i.row.retracted}


def _domain(store: Store, event: Row) -> str:
    src = store.get("sources", event.source_id)
    return src.domain if src else "?"


def _item_lines(store: Store, item: Item, verbose: bool, merged: bool) -> list[str]:
    from .read import _describe
    verdict = item.verdict
    mark = "  " if (merged or item.action == "auto") else "? "
    body = verdict.diff if (verdict and verdict.diff and not verbose) else None
    if body is None:
        body = _describe(store, item.table, item.row)
    else:
        body = f"{item.row.id}  {body}"
    out = [f"    {mark}{body}"]
    if verdict and verdict.action != "auto" and not merged:
        out.extend(f"        \u2190 {reason}" for reason in why_held(verdict))
    return out
