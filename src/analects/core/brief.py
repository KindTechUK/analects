"""The brief: what an agent reads before it researches (D14).

Compact by default, because it is read at the start of every session: header,
compiled truth, then only what needs attention — Verify, Contested, Stale,
Rumours, Deferred, Questions, Pending — and a one-line relation summary. A clean
entity briefs in a few lines. `--full` adds every current value, the status
timeline and the event timeline.

Wide mode (D23) runs the same checks over a set — a watchlist or a query — and
ranks the entities by how much attention they need.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..packs.loader import Schema
from .checks import (Finding, contested, expectations, firm, render_milestones, rumours, stale,
                     status_milestones, status_timeline, verify)
from .config import Config, load_config
from .notes import Truth, latest_truth, open_deferred, open_questions
from .read import EntityView, get_entity, render_entity
from .store import Store, clock_date, utcnow
from .values import render_value

TOKEN_BUDGET = 400          # compact brief, per entity (D14)
ITEMS_PER_SECTION = 5


@dataclass
class Brief:
    view: EntityView
    truth: Truth | None
    verify: list[Finding]
    contested: list[Finding]
    stale: list[Finding]
    rumours: list[Finding]
    deferred: list[Any]
    questions: list[Any]
    pending: int
    external_ids: dict[str, str] = field(default_factory=dict)
    gaps: list[Finding] = field(default_factory=list)                  # D48
    dismissed: int = 0                  # findings a live dismissal hides (D48c)
    status: tuple[str, str] | None = None             # (value, since)
    status_steps: list[tuple[str, str]] = field(default_factory=list)  # (date, value)
    milestones: list[dict] = field(default_factory=list)  # D49d
    timeline: list[tuple[str, str]] = field(default_factory=list)      # (date, what)
    #: searches that found nothing and still stand, per property (D55): not
    #: attention, but what the next researcher should not repeat blindly
    tried: list[dict] = field(default_factory=list)

    @property
    def attention(self) -> int:
        """How much this entity needs looking at — the worklist's ranking."""
        return (3 * len(self.verify) + 2 * len(self.contested) + 2 * len(self.stale)
                + sum(f.severity for f in self.gaps)       # a probable error counts 3
                + len(self.questions) + len(self.deferred))

    @property
    def last_confirmed(self) -> str:
        dates = [st.current.newest_recorded for st in self.view.state.values() if st.current]
        return max(dates) if dates else ""


def build_brief(store: Store, schema: Schema, entity_id: str, *,
                cfg: Config | None = None, on: date | None = None,
                props: set[str] | None = None, since: str | None = None) -> Brief:
    cfg = cfg or load_config()
    on = on or clock_date()
    view = get_entity(store, schema, entity_id, cfg=cfg, on=on)
    spec = schema.entity(view.type_name)
    relations = {**view.out_edges, **view.in_edges}

    external_ids = {name: render_value(view.state[name].current.stored)
                    for name in spec.identity.external_ids
                    if name in view.state and view.state[name].current}

    status = None
    status_prop = spec.status_machine.property if spec.status_machine else (
        "status" if "status" in spec.properties else None)
    if status_prop and status_prop in view.state and view.state[status_prop].current:
        current = view.state[status_prop].current
        status_since = min(e.claim.get("valid_from") or e.claim.recorded_at
                           for e in current.evidence)[:10]
        status = (render_value(current.stored), status_since)

    from .identity import members
    member_ids = members(store, entity_id)
    marks = ",".join("?" for _ in member_ids)
    pending = sum(store.query(
        f"SELECT COUNT(*) AS n FROM {table} WHERE entity_id IN ({marks}) AND status='staged'",
        member_ids)[0].n for table in ("claims", "truths", "questions", "deferred"))

    # a finding someone dismissed, with a reason, stays out of the brief until
    # the entity changes (D48c)
    from .gaps import undismissed
    hidden = 0

    def shown(found: list[Finding]) -> list[Finding]:
        nonlocal hidden
        kept, n = undismissed(store, entity_id, found)
        hidden += n
        return kept

    return Brief(
        view=view,
        truth=latest_truth(store, entity_id),
        verify=shown(verify(store, spec, entity_id, view.state, props, relations)),
        contested=shown(contested({**view.state, **relations}, props)),
        stale=shown(stale(spec, view.state, on, props)),
        rumours=rumours({**view.state, **relations}, props),
        deferred=open_deferred(store, entity_id),
        questions=open_questions(store, entity_id),
        pending=pending,
        external_ids=external_ids,
        gaps=shown(expectations(spec, view, props)),
        dismissed=hidden,
        status=status,
        status_steps=status_timeline(store, spec, entity_id),
        milestones=status_milestones(store, spec, entity_id, cfg),
        timeline=entity_timeline(store, schema, entity_id, since=since),
        tried=tried(store, entity_id, props),
    )


def tried(store: Store, entity_id: str, props: set[str] | None = None) -> list[dict]:
    """The latest search per property that found nothing newer or could not be
    read, while nothing merged since has overtaken it (D49, D55)."""
    from .refresh import last_attempts, searched
    attempts = last_attempts(store, entity_id)
    out = []
    for prop in sorted(attempts):
        if props and not set(prop.replace("|", ",").split(",")) & props:
            continue
        a = searched(store, entity_id, prop, attempts)
        if a:
            out.append({"property": prop, **a})
    return out


def render_tried(t: dict) -> str:
    return (f"{t['property']}: {t['outcome'].replace('_', ' ')} {t['at'][:10]}"
            + (f" — {_trim(t['note'], 90)}" if t.get("note") else ""))


# ------------------------------------------------------------------- render


def render_brief(brief: Brief, schema: Schema, *, full: bool = False) -> str:
    view = brief.view
    ids = "  ".join(f"{k} {v}" for k, v in brief.external_ids.items())
    lines = [f"{view.name()}  [{view.type_name}]  {view.entity.id}" + (f"  · {ids}" if ids else "")]
    if brief.status:
        lines.append(f"status: {brief.status[0]} (since {brief.status[1]})")
    if len(brief.milestones) > 1:
        lines.append(f"milestones: {render_milestones(brief.milestones)}")

    if brief.truth:
        lines.append(f"truth [inference · {brief.truth.updated}]: {brief.truth.text}")
        if brief.truth.newer_claims:
            lines.append(f"  ! {brief.truth.newer_claims} claim(s) merged since this was "
                         f"written — it may be out of date")
        if brief.truth.unseen:
            from .heads import render_unseen
            lines.append(f"  ! {render_unseen(brief.truth.unseen)} — read them before "
                         "you rewrite it")
    else:
        lines.append("truth: (none yet — `analects truth <entity> --set \"...\"`)")

    def section(title: str, items: list[str]) -> None:
        if not items:
            return
        lines.append(f"{title}:")
        for item in items[:ITEMS_PER_SECTION]:
            lines.append(f"  - {item}")
        if len(items) > ITEMS_PER_SECTION:
            lines.append(f"  (+{len(items) - ITEMS_PER_SECTION} more — `--full`)")

    section("verify", [f.text for f in brief.verify])
    section("contested", [f.text for f in brief.contested])
    section("stale", [f.text for f in brief.stale])
    section("gaps", [f.text for f in brief.gaps])
    section("rumours", [f.text for f in brief.rumours])

    summary = relation_summary(view)
    if summary:
        lines.append(f"relations: {summary}")

    section("deferred", [f"{d.id}  “{_trim(d.text)}”  ({d.reason})"
                         for d in brief.deferred])
    section("questions", [f"{q.id}  {_trim(q.text)}" for q in brief.questions])
    section("tried", [render_tried(t) for t in brief.tried])
    if brief.pending:
        lines.append(f"pending: {brief.pending} staged row(s) — `analects review`")
    if brief.dismissed:
        lines.append(f"dismissed: {brief.dismissed} finding(s), until it changes "
                     f"— `analects gaps --ids {view.entity.id} --include-dismissed`")
    if not (brief.verify or brief.contested or brief.stale or brief.rumours
            or brief.gaps or brief.deferred or brief.questions):
        lines.append("nothing needs attention.")

    text = "\n".join(lines)
    if not full:
        return _fit(text)

    lines = [text, "", "--- current values ---", render_entity(view, schema)]
    if len(brief.status_steps) > 1:
        lines += ["", "--- status timeline ---",
                  " \u2192 ".join(f"{value} ({when})" for when, value in brief.status_steps)]
    if brief.timeline:
        lines += ["", "--- timeline ---", *(f"{when}  {what}" for when, what in brief.timeline)]
    return "\n".join(lines)


def relation_summary(view: EntityView) -> str:
    """One line: which relations exist, not every member of every set."""
    parts = []
    for name, st in list(view.out_edges.items()) + list(view.in_edges.items()):
        if st.events:
            parts.append(f"{name} {len(st.events)} event(s), latest {st.events[0].newest[:10]}")
            continue
        values = st.values if st.spec.multi else ([st.current] if st.current else [])
        if not values:
            continue
        labels = [render_value(v.stored) for v in values]
        shown = ", ".join(labels[:2]) + (f" +{len(labels) - 2}" if len(labels) > 2 else "")
        parts.append(f"{name} {shown}")
    return " · ".join(parts)


def entity_timeline(store: Store, schema: Schema, entity_id: str,
                    since: str | None = None) -> list[tuple[str, str]]:
    """Everything that happened to an entity, oldest first: events, and every
    start and end of a state — a party joined, an operator handed over, a post
    left. Incoming relations are included from the other entity's side.
    Rumours, projections and retractions are left out: this is the record."""
    from .relations import entity_label

    entity = store.get("entities", entity_id)
    spec = schema.entity(entity.type)
    rows: list[tuple[str, str]] = []

    def temporal_of(owner_type: str, name: str) -> str | None:
        owner = schema.entity(owner_type)
        if name in owner.properties:
            return owner.properties[name].temporal
        edge = owner.edges.get(name)
        return edge.temporal if edge and not edge.is_alias else None

    def label_of(stored: dict) -> str:
        if stored.get("ref"):
            text = entity_label(store, stored["value"], schema)
            attrs = stored.get("attributes") or {}
            return text + (f" ({', '.join(f'{k}={v}' for k, v in attrs.items())})"
                           if attrs else "")
        return render_value(stored)

    claims = store.query(
        "SELECT * FROM claims WHERE entity_id=? AND status='merged' AND retracted=0 "
        "AND kind IN ('stated','derived')", (entity_id,))
    def weak(c) -> str:
        if firm(store, c):
            return ""
        src = store.get("sources", store.get("events", c.event_id).source_id)
        return f"  (unverified \u2014 {src.domain})"

    for c in claims:
        temporal = temporal_of(entity.type, c.property)
        stored = json.loads(c.value)
        _add(rows, temporal, c.property, label_of(stored), c, weak(c))

    for ref in schema.incoming_edges(entity.type):
        for c in store.query(
                "SELECT c.* FROM claims c JOIN entities e ON e.id=c.entity_id "
                "WHERE c.property=? AND e.type=? AND c.status='merged' AND c.retracted=0 "
                "AND c.kind IN ('stated','derived') AND json_extract(c.value,'$.value')=?",
                (ref.edge, ref.subject_type, entity_id)):
            name = schema.alias_for(entity.type, ref.subject_type, ref.edge) or \
                f"\u2190 {ref.subject_type}.{ref.edge}"
            stored = json.loads(c.value)
            other = {"value": c.entity_id, "ref": True,
                     "attributes": stored.get("attributes")}
            _add(rows, ref.spec.temporal, name, label_of(other), c, weak(c))

    rows = sorted(set(rows))
    # A value that ends and restarts on the same day (re-elected for the same seat)
    # is continuity, not a change: drop the pair.
    starts = {(d, w) for d, w in rows if " \u2192 " in w}
    continuous: set[tuple[str, str]] = set()
    for d, w in rows:
        if w.endswith(" ended") and ": " in w:
            name, label = w[:-len(" ended")].split(": ", 1)
            restart = (d, f"{name} \u2192 {label}")
            if restart in starts:
                continuous |= {(d, w), restart}
    rows = [r for r in rows if r not in continuous]
    if since:
        rows = [r for r in rows if r[0] >= since]
    return rows


def _add(rows: list, temporal: str | None, name: str, label: str, claim,
         weak: str = "") -> None:
    """`weak` labels a claim too thin to stand alone: shown, never presented as fact."""
    if temporal == "event":
        rows.append(((claim.get("valid_from") or claim.recorded_at)[:10],
                     f"{name}: {label}{weak}"))
    elif temporal == "valid_range":
        if claim.get("valid_from"):
            rows.append((claim.valid_from[:10], f"{name} \u2192 {label}{weak}"))
        if claim.get("valid_to"):
            # "ended by" is an upper bound: it had stopped by then, date unknown (D52)
            by = " (by then at the latest)" if claim.get("ended") == "by" else ""
            rows.append((claim.valid_to[:10], f"{name}: {label} ended{by}{weak}"))


def _fit(text: str) -> str:
    """Keep a compact brief near its token budget (~4 characters a token)."""
    limit = TOKEN_BUDGET * 4
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit("\n", 1)[0]
    return cut + "\n(… brief truncated at ~400 tokens — `analects brief <entity> --full`)"


def _trim(text: str, limit: int = 70) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def brief_json(brief: Brief) -> dict[str, Any]:
    return {
        "id": brief.view.entity.id,
        "type": brief.view.type_name,
        "name": brief.view.name(),
        "external_ids": brief.external_ids,
        "status": {"value": brief.status[0], "since": brief.status[1]} if brief.status else None,
        "truth": {"text": brief.truth.text, "updated": brief.truth.updated,
                  "newer_claims": brief.truth.newer_claims,
                  "unseen": brief.truth.unseen} if brief.truth else None,
        "verify": [f.json() for f in brief.verify],
        "contested": [f.json() for f in brief.contested],
        "stale": [f.json() for f in brief.stale],
        "gaps": [f.json() for f in brief.gaps],
        "rumours": [f.json() for f in brief.rumours],
        "relations": relation_summary(brief.view),
        "deferred": [{"id": d.id, "text": d.text, "reason": d.reason} for d in brief.deferred],
        "questions": [{"id": q.id, "text": q.text} for q in brief.questions],
        "pending": brief.pending,
        "dismissed": brief.dismissed,
        "attention": brief.attention,
        "timeline": [{"date": d, "what": w} for d, w in brief.timeline],
        "tried": brief.tried,
    }


# ------------------------------------------------------------------ wide mode


OPERATORS = (">=", "<=", "!=", "=", ">", "<", "~")


def parse_where(clause: str) -> tuple[str, str, Any]:
    """`region=TX`, `it_power_mw>=100`, `status in [construction, energised]`."""
    clause = clause.strip()
    if " in [" in clause and clause.endswith("]"):
        field_name, values = clause.split(" in [", 1)
        return field_name.strip(), "in", [v.strip() for v in values[:-1].split(",")]
    for op in OPERATORS:
        if op in clause:
            field_name, value = clause.split(op, 1)
            return field_name.strip(), op, value.strip()
    raise ValueError(f"cannot read {clause!r}: use field=value, field>=value, "
                     f"field~text or \"field in [a, b]\"")


def query(store: Store, schema: Schema, type_name: str, where: list[str], *,
          cfg: Config | None = None, on: date | None = None, as_of: str | None = None,
          known_at: str | None = None) -> list[EntityView]:
    """Entities of a type whose CURRENT values match every clause — current as of
    `as_of`, as we knew it at `known_at`, when given."""
    cfg = cfg or load_config()
    spec = schema.entity(type_name)
    clauses = [parse_where(w) for w in where]
    for field_name, _, _ in clauses:
        if field_name not in spec.properties and field_name not in spec.edges:
            raise ValueError(f"{type_name} has no property or edge {field_name!r}")

    out = []
    for row in store.query("SELECT id FROM entities WHERE type=? AND status='merged' "
                           "ORDER BY created_at", (type_name,)):
        view = get_entity(store, schema, row.id, cfg=cfg, on=on, as_of=as_of,
                          known_at=known_at)
        if all(_matches(view, c) for c in clauses):
            out.append(view)
    return out


def query_rows(views: list[EntityView], columns: list[str], *, sort: str | None = None,
               desc: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
    """The matches as rows: the columns asked for, and the claims behind them
    (D50b). A number sorts as a number; an empty cell sorts last."""
    rows = []
    for v in views:
        row: dict[str, Any] = {"id": v.entity.id, "name": v.name()}
        claims: list[str] = []
        for col in columns:
            st = v.state.get(col) or v.out_edges.get(col) or v.in_edges.get(col)
            vals = (st.values if st is not None and st.spec.multi
                    else [st.current] if st is not None and st.current else [])
            shown = []
            for sv in vals:
                stored = sv.stored
                shown.append(stored.get("label") if stored.get("ref") else
                             stored.get("value") if isinstance(stored.get("value"), (int, float))
                             and not isinstance(stored.get("value"), bool)
                             else render_value(stored))
                claims += [e.claim.id for e in sv.evidence]
            row[col] = shown[0] if len(shown) == 1 else ("; ".join(str(x) for x in shown)
                                                        if shown else None)
        row["claim_ids"] = sorted(set(claims))
        rows.append(row)
    if sort:
        def key(r):
            v = r.get(sort)
            return (v is None, 0 if isinstance(v, (int, float)) else 1,
                    v if isinstance(v, (int, float)) else str(v or "").lower())
        present = [r for r in rows if r.get(sort) is not None]
        missing = [r for r in rows if r.get(sort) is None]
        present.sort(key=key, reverse=desc)
        rows = present + missing
    return rows[:limit] if limit else rows


def _current_values(view: EntityView, field_name: str) -> list[Any]:
    st = view.state.get(field_name) or view.out_edges.get(field_name)
    if st is None:
        return []
    values = st.values if st.spec.multi else ([st.current] if st.current else [])
    out = []
    for v in values:
        out.append(v.stored.get("value"))
        if v.stored.get("label"):
            out.append(v.stored["label"])
    return out


def _matches(view: EntityView, clause: tuple[str, str, Any]) -> bool:
    field_name, op, expected = clause
    actual = _current_values(view, field_name)
    if op == "in":
        return any(str(a).lower() in {e.lower() for e in expected} for a in actual)
    if op == "!=":
        return all(str(a).lower() != expected.lower() for a in actual)
    for a in actual:
        if op == "=" and str(a).lower() == expected.lower():
            return True
        if op == "~" and expected.lower() in str(a).lower():
            return True
        if op in (">", ">=", "<", "<="):
            left, right = _comparable(a, expected)
            if left is None:
                continue
            if (op == ">" and left > right) or (op == ">=" and left >= right) or \
                    (op == "<" and left < right) or (op == "<=" and left <= right):
                return True
    return False


def _comparable(actual: Any, expected: str) -> tuple[Any, Any]:
    try:
        return float(actual), float(expected)
    except (TypeError, ValueError):
        if isinstance(actual, str):
            return actual, expected          # ISO dates compare as strings
        return None, None


# ----------------------------------------------------------------- watchlists


def watch_add(store: Store, name: str, *, type_name: str | None = None,
              where: list[str] | None = None, ids: list[str] | None = None,
              props: list[str] | None = None) -> None:
    if not (where or ids):
        raise ValueError("a watchlist needs --where clauses (with --type) or --ids")
    if where and not type_name:
        raise ValueError("a query watchlist needs --type")
    for clause in where or []:
        parse_where(clause)
    store.db.execute(
        "INSERT OR REPLACE INTO watchlists(name, type, query, ids, props, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (name, type_name, json.dumps(where or []), json.dumps(ids or []),
         json.dumps(props or []), utcnow()))
    store.commit()


def watch_list(store: Store) -> list[dict]:
    return [{"name": r.name, "type": r.type, "where": json.loads(r.query),
             "ids": json.loads(r.ids), "props": json.loads(r.props)}
            for r in store.query("SELECT * FROM watchlists ORDER BY name")]


def watch_rm(store: Store, name: str) -> bool:
    cur = store.db.execute("DELETE FROM watchlists WHERE name=?", (name,))
    store.commit()
    return cur.rowcount > 0


def watch_members(store: Store, schema: Schema, name: str, *, cfg: Config | None = None,
                  on: date | None = None) -> tuple[list[str], list[str]]:
    """(entity ids, props) for a watchlist or scope. A query is re-run each time;
    a scope's anchor and exclusions apply too (D45)."""
    rows = store.query("SELECT * FROM watchlists WHERE name=?", (name,))
    if not rows:
        known = ", ".join(w["name"] for w in watch_list(store)) or "none"
        raise ValueError(f"no watchlist {name!r}. Known: {known}")
    from .scopes import scope_members
    members, _ = scope_members(store, schema, name, cfg=cfg, on=on)
    return members, json.loads(rows[0].props)


@dataclass
class SetBrief:
    name: str
    briefs: list[Brief]
    props: list[str]

    @property
    def worklist(self) -> list[Brief]:
        """Entities needing attention, most first; ties go to the least recently
        confirmed, which is the one most likely to have moved on."""
        return sorted([b for b in self.briefs if b.attention],
                      key=lambda b: (-b.attention, b.last_confirmed))


def build_set_brief(store: Store, schema: Schema, name: str, ids: list[str],
                    props: list[str], *, cfg: Config | None = None,
                    on: date | None = None) -> SetBrief:
    wanted = set(props) if props else None
    briefs = [build_brief(store, schema, i, cfg=cfg, on=on, props=wanted) for i in ids]
    return SetBrief(name, briefs, props)


def render_set_brief(sb: SetBrief) -> str:
    """A table (~60 tokens an entity), then the worklist."""
    if not sb.briefs:
        return f"{sb.name}: no entities."
    lines = [f"{sb.name}: {len(sb.briefs)} entities"
             + (f" · sweep: {', '.join(sb.props)}" if sb.props else "")]
    for b in sb.briefs:
        status = b.status[0] if b.status else "—"
        values = []
        for prop in sb.props:
            st = b.view.state.get(prop)
            if st and st.current:
                values.append(f"{prop} {render_value(st.current.stored)}")
            elif st and st.values:
                values.append(f"{prop} " + ", ".join(render_value(x.stored) for x in st.values))
        flags = []
        for label, items in (("verify", b.verify), ("contested", b.contested),
                             ("stale", b.stale), ("gaps", b.gaps),
                             ("questions", b.questions), ("deferred", b.deferred)):
            if items:
                flags.append(f"{len(items)} {label}")
        lines.append(f"  {_trim(b.view.name(), 34):<34}  {status:<14} "
                     f"{'  '.join(values)}  {'· '.join(flags) or 'ok'}")
    work = sb.worklist
    shared = _shared_findings(sb)
    lines.append("")
    if shared:
        lines.append("true of the whole set:")
        lines.extend(f"  - {text}" for text in shared)
        lines.append("")
    shapes = shared_shapes(shared)
    ranked = []
    for b in work:
        own = [f.text for f in b.verify + b.contested + b.stale + b.gaps
               if _shape(f.text) not in shapes]
        if own or b.questions or b.deferred:
            ranked.append((b, own[0] if own else "open questions / deferred items"))
    if ranked:
        lines.append("worklist (most attention first):")
        for i, (b, why) in enumerate(ranked, 1):
            lines.append(f"  {i}. {b.view.name()} — {_trim(why, 90)}")
    elif shared:
        lines.append("worklist: nothing here stands out — what is true of one is true "
                     "of all of them. Corroborate the set, not an entity.")
    else:
        lines.append("worklist: nothing needs attention.")
    return "\n".join(lines)


#: The phrases that say what KIND of finding this is. A shape is the property it
#: is about plus one of these, so "it_power_mw is thinly sourced" and
#: "it_power_mw is disputed" are different findings about the same property.
FINDING_PHRASES = ("rest on", "unverified update", "is the best available",
                   "was never checked", "conflicting record", "last confirmed",
                   "is also held by", "stepped back", "has sat in",
                   "has not been confirmed", "withdrew")


def _shape(text: str) -> str:
    """A finding with its specifics removed, so two entities' versions match."""
    prop, _, body = text.partition(": ")
    if not body:
        prop, body = "*", text
    for phrase in FINDING_PHRASES:
        if phrase in body:
            return f"{prop}|{phrase}"
    return f"{prop}|" + re.sub(r"[0-9][0-9,.]*", "N", body)[:40]


def shared_shapes(shared: list[str]) -> set[str]:
    return {_shape(text) for text in shared}


def _shared_findings(sb: SetBrief, floor: float = 0.7) -> list[str]:
    """Findings that nearly every entity in the set has.

    A sweep over an imported set gave all eight entities the identical worklist
    line, because the finding was about the import, not about any one site. What
    is true of everything tells you nothing about which to look at first, so it
    is said once about the set and dropped from the ranking (D32d).
    """
    if len(sb.briefs) < 3:
        return []
    counts: dict[str, tuple[int, str]] = {}
    for b in sb.briefs:
        found = b.verify + b.contested + b.stale + b.gaps
        for shape in {_shape(f.text) for f in found}:
            text = next(f.text for f in found if _shape(f.text) == shape)
            n, example = counts.get(shape, (0, text))
            counts[shape] = (n + 1, example)
    need = floor * len(sb.briefs)
    return [example for _, (n, example) in sorted(counts.items()) if n >= need]


def set_brief_json(sb: SetBrief) -> dict[str, Any]:
    return {"name": sb.name, "props": sb.props,
            "entities": [brief_json(b) for b in sb.briefs],
            "worklist": [b.view.entity.id for b in sb.worklist]}
