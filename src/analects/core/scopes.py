"""Scopes and sweeps: keeping a population complete (D45).

A brief answers "what do we know about X". A scope answers the other question —
"have we found everything that belongs here, and when did we last look where new
members show up". Checking one company's projects against an outside list found
ten of eighteen missing, for three reasons this module exists to remove:

- a scope decision ("US only") that was made and never written down, so what was
  excluded on purpose looked exactly like what was never found;
- one way of looking (the company's own name, one tracker), with no record of
  which ways had been tried, or when;
- no way to say "we believe the set is N", so a gap could not show.

Four things, all generic across packs:

- a **scope** is a watchlist with a membership rule (type, clauses, and an
  *anchor*: members hold a current edge to it, in either direction), inclusion
  criteria in words, and named exclusions;
- **coverage** is a staged, cited statement that the set is N (D45b);
- a **channel** is somewhere members show up, with a cadence; a **sweep** records
  which channels were looked at and when; a **candidate** is what a channel
  pointed at, and its disposition is kept, so nothing is rediscovered (D45c);
- the **sweep plan** is all of that as data, for whatever does the research — a
  Claude Code fan-out today, a hosted research session later (D45d).

Nothing here writes to the graph on its own. New members arrive through `check`
and `write`, under the write policy, like everything else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..ids import new_id
from ..packs.loader import Schema
from .brief import _matches, build_set_brief, parse_where, watch_list
from .config import Config, load_config
from .read import get_entity
from .sources import normalise_text, with_source_types
from .store import Row, Store, clock_date, utcnow
from .usage import SHAPE as USAGE_SHAPE
from .writes import WriteError, _require_event, declared_actor, resolve_ref

KINDS = ("newsroom", "tracker", "register", "press", "importer", "query", "list")
ROLES = ("discovery", "evidence")
DISPOSITIONS = ("open", "matched", "added", "excluded", "unsourced", "duplicate")
#: Dispositions that close a candidate. Anything else stays on the worklist.
FINAL = ("matched", "added", "excluded", "unsourced", "duplicate")

#: What every researcher is told, whatever runs the sweep (D45d). The same rules
#: the skill states; repeated here because a sweep plan is read by agents that
#: may never have seen the skill.
EVIDENCE_RULES = [
    "A channel with role `discovery` points at candidates; it is never evidence. "
    "Find the primary document (the company, the regulator, the register, local "
    "reporting) before anything is written.",
    "Every value needs a source URL, a locator and the exact words, checked against "
    "the whole text you read (`analects check`).",
    "Resolve every candidate: matched, added, excluded under a named rule of this "
    "scope, or unsourced — never silently dropped.",
    "A statement of how many there are (\"five campuses\") is coverage: stage it "
    "with `analects coverage add`, citing the event.",
    "New entities go through the write policy. Report what is waiting; do not "
    "merge on the user's behalf unless they said so, and then say so in --why.",
]


# ------------------------------------------------------------------ scopes


@dataclass
class Exclusion:
    rule: str                   # "country!=US" or "orbital: no site or country"
    clause: tuple | None        # parsed, when the rule is machine-checkable

    def json(self) -> dict:
        return {"rule": self.rule, "machine": self.clause is not None}


def _exclusion(spec_fields: set[str], rule: str) -> Exclusion:
    try:
        clause = parse_where(rule)
    except ValueError:
        return Exclusion(rule, None)
    return Exclusion(rule, clause if clause[0] in spec_fields else None)


def scope_add(store: Store, schema: Schema, name: str, *, type_name: str,
              where: list[str] | None = None, ids: list[str] | None = None,
              props: list[str] | None = None, anchor: str | None = None,
              anchor_edges: list[str] | None = None, criteria: str | None = None,
              exclusions: list[str] | None = None) -> dict:
    """Create or replace a scope. A watchlist is a scope with no criteria."""
    spec = schema.entity(type_name)
    fields = set(spec.properties) | set(spec.edges)
    for clause in where or []:
        if parse_where(clause)[0] not in fields:
            raise ValueError(f"{type_name} has no property or edge "
                             f"{parse_where(clause)[0]!r}")
    anchor_id = None
    if anchor:
        anchor_id = resolve_ref(store, schema, anchor)
        if not anchor_edges:
            raise ValueError("an anchor needs --anchor-edges: which edges make "
                             "something a member (e.g. developer,operator)")
    if not (where or ids or anchor_id):
        raise ValueError("a scope needs members: --where clauses, --ids or --anchor")
    shared = _is_shared(store, name)
    store.db.execute(
        "INSERT OR REPLACE INTO watchlists(name, type, query, ids, props, created_at, "
        "anchor, anchor_edges, criteria, exclusions, shared) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (name, type_name, json.dumps(where or []), json.dumps(ids or []),
         json.dumps(props or []), utcnow(), anchor_id, json.dumps(anchor_edges or []),
         criteria, json.dumps(exclusions or []), int(shared)))
    store.commit()
    _write_through(store, schema, name)
    return scope_get(store, schema, name)


def scope_get(store: Store, schema: Schema, name: str) -> dict:
    rows = store.query("SELECT * FROM watchlists WHERE name=?", (name,))
    if not rows:
        known = ", ".join(w["name"] for w in watch_list(store)) or "none"
        raise ValueError(f"no scope {name!r}. Known: {known}")
    w = rows[0]
    fields: set[str] = set()
    if w.type:
        spec = schema.entity(w.type)
        fields = set(spec.properties) | set(spec.edges)
    return {"name": w.name, "type": w.type, "where": json.loads(w.query or "[]"),
            "ids": json.loads(w.ids or "[]"), "props": json.loads(w.props or "[]"),
            "anchor": w.get("anchor"),
            "anchor_edges": json.loads(w.get("anchor_edges") or "[]"),
            "criteria": w.get("criteria"),
            "exclusions": [_exclusion(fields, r).json()
                           for r in json.loads(w.get("exclusions") or "[]")],
            "shared": bool(w.get("shared"))}


def _edge_name(key: str) -> str:
    """`← data_center.developer` → developer; an alias display is its own name."""
    return key.rsplit(".", 1)[-1].lstrip("← ").strip()


def anchor_members(store: Store, schema: Schema, anchor_id: str, type_name: str,
                   edges: list[str], *, cfg: Config | None = None,
                   on: date | None = None) -> list[str]:
    """Entities of `type_name` holding a CURRENT edge of these kinds to the anchor,
    in either direction. Read from the anchor's side, so it costs one view."""
    view = get_entity(store, schema, anchor_id, cfg=cfg, on=on)
    wanted = set(edges)
    out: list[str] = []
    for key, st in list(view.in_edges.items()) + list(view.out_edges.items()):
        if _edge_name(key) not in wanted and key not in wanted:
            continue
        values = st.values if st.spec.multi else ([st.current] if st.current else [])
        for v in values:
            other = v.stored.get("value")
            entity = store.get("entities", other) if other else None
            if entity is not None and entity.type == type_name:
                out.append(other)
    return list(dict.fromkeys(out))


def scope_members(store: Store, schema: Schema, name: str, *, cfg: Config | None = None,
                  on: date | None = None) -> tuple[list[str], list[tuple[str, str]]]:
    """(members, excluded) — excluded is [(entity id, rule)] for anything the rule
    would otherwise admit but a machine-checkable exclusion keeps out."""
    from .brief import query
    cfg = cfg or load_config()
    sc = scope_get(store, schema, name)
    ids = list(sc["ids"])
    if sc["where"] and not sc["anchor"]:
        ids += [v.entity.id for v in query(store, schema, sc["type"], sc["where"],
                                           cfg=cfg, on=on)]
    if sc["anchor"]:
        anchored = anchor_members(store, schema, sc["anchor"], sc["type"],
                                  sc["anchor_edges"], cfg=cfg, on=on)
        if sc["where"]:
            clauses = [parse_where(w) for w in sc["where"]]
            anchored = [i for i in anchored
                        if all(_matches(get_entity(store, schema, i, cfg=cfg, on=on), c)
                               for c in clauses)]
        ids += anchored
    ids = list(dict.fromkeys(ids))

    spec = schema.entity(sc["type"]) if sc["type"] else None
    fields = (set(spec.properties) | set(spec.edges)) if spec else set()
    machine = [e for e in (_exclusion(fields, x["rule"]) for x in sc["exclusions"])
               if e.clause]
    members, excluded = [], []
    for entity_id in ids:
        view = get_entity(store, schema, entity_id, cfg=cfg, on=on) if machine else None
        hit = next((e.rule for e in machine if _matches(view, e.clause)), None)
        if hit:
            excluded.append((entity_id, hit))
        else:
            members.append(entity_id)
    return members, excluded


# --------------------------------------------------------------- channels



# ------------------------------------------------------------ a scope's parts
#
# What the importers and the site ask of a scope's members, read the engine's
# way (D63): merged entities, retractions and superseded values accounted for,
# and — for an importer, which reads what it has just written — staged work too.

#: The edges by which a company is behind a site: its permits' applicant, and
#: its developer, operator and owner (D61).
BEHIND = (("permit", "applicant"), ("data_center", "developer"),
          ("data_center", "operator"), ("data_center", "owner"))


def scope_sites(store: Store, schema: Schema, name: str, *,
                include_staged: bool = True) -> list[dict]:
    """Each member of a scope, with its name, its point and the claim that holds it."""
    from .read import held_values, value_of
    out = []
    for member in scope_members(store, schema, name)[0]:
        point = held_values(store, schema, member, "coordinates",
                            include_staged=include_staged)
        out.append({"id": member,
                    "name": value_of(store, schema, member, "name",
                                     include_staged=include_staged) or member,
                    "point": str(point[0][0]) if point else None,
                    "point_claim": point[0][1] if point else None})
    return sorted(out, key=lambda s_: s_["name"])


def scope_councils(store: Store, schema: Schema, name: str) -> list[str]:
    """The councils a scope's sites apply to, as the graph names them: each once,
    in the spelling its councillors are held under, else the one most of its
    sites hold ("The City of Edinburgh Council", as its own pages say, over
    MapIt's "City of Edinburgh Council", D66)."""
    from collections import Counter

    from .importers.councillors import council_slug
    from .read import value_of
    held = Counter(c for c in (value_of(store, schema, m, "planning_authority")
                               for m in scope_members(store, schema, name)[0]) if c)
    sitting = {json.loads(r.value).get("value") for r in store.query(
        "SELECT DISTINCT value FROM claims WHERE property = 'council' "
        "AND status = 'merged' AND retracted = 0")}
    best: dict[str, str] = {}
    for council, n in sorted(held.items(),
                             key=lambda cn: (cn[0] not in sitting, -cn[1], cn[0])):
        best.setdefault(council_slug(council), council)
    return sorted(best.values())


def linked_organisations(store: Store, schema: Schema, name: str | None, *,
                         include_staged: bool = True) -> list[dict]:
    """Every organisation behind a scope's sites — an applicant on one of its
    permits, or its developer, operator or owner — with its number if held. A
    public page passes `include_staged=False`: what waits for review is left out."""
    from .read import held_values, value_of
    if not name:
        return []
    orgs: dict[str, None] = {}
    for site in scope_members(store, schema, name)[0]:
        for edge in ("developer", "operator", "owner"):
            for org, _ in held_values(store, schema, site, edge,
                                      include_staged=include_staged):
                orgs[org] = None
        for permit, _ in held_values(store, schema, site, "has_permit",
                                     include_staged=include_staged):
            for org, _ in held_values(store, schema, permit, "applicant",
                                      include_staged=include_staged):
                orgs[org] = None
    out = [{"id": org,
            "name": value_of(store, schema, org, "name", include_staged=include_staged) or org,
            "number": value_of(store, schema, org, "companies_house_id",
                               include_staged=include_staged)}
           for org in orgs if store.get("entities", org)]
    return sorted(out, key=lambda o: o["name"])

def channel_add(store: Store, scope: str, name: str, *, kind: str, how: str | None = None,
                role: str = "discovery", cadence_days: int | None = None,
                local_only: bool = False, note: str | None = None) -> str:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    if not store.query("SELECT name FROM watchlists WHERE name=?", (scope,)):
        raise ValueError(f"no scope {scope!r}")
    existing = store.query("SELECT * FROM channels WHERE scope=? AND name=?", (scope, name))
    id_ = existing[0].id if existing else new_id("channel")
    # what runs learnt about the channel outlives a refresh of its template (D55)
    lessons = existing[0].get("lessons") if existing else None
    store.db.execute(
        "INSERT OR REPLACE INTO channels(id, scope, name, kind, how, role, cadence_days, "
        "local_only, note, created_at, lessons) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (id_, scope, name, kind, how, role, cadence_days, int(local_only), note, utcnow(),
         lessons))
    store.commit()
    if not local_only:
        _write_through(store, None, scope)
    return id_


def channels_from_pack(store: Store, schema: Schema, scope: str, *,
                       cfg: Config | None = None) -> dict[str, list]:
    """Instantiate the pack's discovery templates for this scope (D45c).

    The pack knows where things of this type show up; the scope knows who the
    anchor is and which counties its members are in. A template that needs an
    anchor is skipped for a scope without one. Existing channels of the same name
    are replaced, so re-running after new members arrive refreshes the counties.
    """
    from .relations import entity_label
    sc = scope_get(store, schema, scope)
    spec = schema.entity(sc["type"])
    members, _ = scope_members(store, schema, scope, cfg=cfg)
    anchor = entity_label(store, sc["anchor"], schema) if sc["anchor"] else None

    def distinct(prop: str) -> str:
        seen: list[str] = []
        for m in members:
            st = get_entity(store, schema, m, cfg=cfg).state.get(prop)
            if st and st.current and st.current.stored.get("value"):
                v = str(st.current.stored["value"])
                if v not in seen:
                    seen.append(v)
        return ", ".join(seen) or f"(no member has a {prop} yet)"

    # a channel that only applies somewhere: instantiate it while a member or an
    # open candidate is there, and say so when it is skipped (D46)
    def applies(clause: str) -> bool:
        parsed = parse_where(clause)
        # a scope defined as "region=Scotland" is about Scotland before it holds
        # anyone: its first run needs the places to look (D57); and a template
        # for "region in [England, Wales]" applies to a scope for England (D64)
        for w in sc["where"]:
            own = parse_where(w)
            if own == parsed or (own[1] == "=" and own[0] == parsed[0]
                                 and _clause_holds(parsed, own[2])):
                return True
        if any(_matches(get_entity(store, schema, m, cfg=cfg), parsed) for m in members):
            return True
        field, op, expected = parsed
        return any(_clause_holds(parsed, (c.get("fields") or {}).get(field))
                   for c in candidate_list(store, scope, open_only=True)
                   if (c.get("fields") or {}).get(field) is not None)

    added, skipped = [], []
    for t in spec.discovery:
        if t.needs_anchor and not anchor:
            skipped.append({"channel": t.name, "why": "the scope has no anchor"})
            continue
        if t.applies_when and not applies(t.applies_when):
            skipped.append({"channel": t.name,
                            "why": f"no member or candidate matches {t.applies_when}"})
            continue
        how = t.how.replace("{anchor}", anchor or sc["name"])
        if "{counties}" in how:
            how = how.replace("{counties}", distinct("county"))
        if "{regions}" in how:
            how = how.replace("{regions}", distinct("region"))
        if "{authorities}" in how:
            how = how.replace("{authorities}", distinct("planning_authority"))
        channel_add(store, scope, t.name, kind=t.kind, how=how, role=t.role,
                    cadence_days=t.cadence_days, note=t.note)
        added.append(t.name)
    return {"added": added, "skipped": skipped}


def channel_rm(store: Store, scope: str, name: str) -> bool:
    cur = store.db.execute("DELETE FROM channels WHERE scope=? AND name=?", (scope, name))
    store.commit()
    if cur.rowcount:
        _write_through(store, None, scope)
    return cur.rowcount > 0


def _last_checked(store: Store, scope: str
                  ) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """When each channel was last looked at, by whom, and what they said of it:
    what they covered and what they could not read, for the next run (D55)."""
    when: dict[str, str] = {}
    by: dict[str, str] = {}
    note: dict[str, str] = {}
    for sweep in store.query("SELECT * FROM sweeps WHERE scope=? ORDER BY created_at",
                             (scope,)):
        for item in json.loads(sweep.checked):
            when[item["channel"]] = sweep.created_at
            if sweep.get("contributor"):
                by[item["channel"]] = sweep.contributor + (
                    f"/{sweep.agent}" if sweep.get("agent") else "")
            if item.get("note"):
                note[item["channel"]] = item["note"]
            else:
                note.pop(item["channel"], None)
    return when, by, note


def lessons_of(row) -> list[dict]:
    try:
        return list(json.loads(row.get("lessons") or "[]"))
    except (TypeError, ValueError):
        return []


LESSON_KINDS = ("playbook", "trap")


def channel_learn(store: Store, scope: str, name: str, *, kind: str, text: str,
                  by: str | None = None) -> dict:
    """What a run learnt about working a channel, kept with it (D55).

    The pack's playbook and traps are the channel as its author wrote it; a
    lesson is what the latest runs found since — an endpoint that moved, a site
    that now refuses automated reads, a naming convention. It is shown after the
    pack's text in every brief, dated and signed, and travels in a shared scope's
    file. The same text twice is kept once.
    """
    if kind not in LESSON_KINDS:
        raise ValueError(f"a lesson is one of {', '.join(LESSON_KINDS)}, not {kind!r}")
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("a lesson needs its text")
    rows = store.query("SELECT * FROM channels WHERE scope=? AND name=?", (scope, name))
    if not rows:
        raise ValueError(f"no channel {name!r} on {scope}: add it (`new_channels`) "
                         "before recording what was learnt about it")
    held = lessons_of(rows[0])
    if any(normalise_text(l["text"]) == normalise_text(text) for l in held):
        return {"channel": name, "kind": kind, "text": text, "kept": False}
    held.append({"kind": kind, "text": text, "by": by, "at": utcnow()[:10]})
    store.db.execute("UPDATE channels SET lessons=? WHERE id=?",
                     (json.dumps(held, ensure_ascii=False), rows[0].id))
    store.commit()
    if not rows[0].local_only:
        _write_through(store, None, scope)
    return {"channel": name, "kind": kind, "text": text, "kept": True}


def channels(store: Store, scope: str, *, on: date | None = None) -> list[dict]:
    today = on or clock_date()
    last, last_by, last_note = _last_checked(store, scope)
    out = []
    for c in store.query("SELECT * FROM channels WHERE scope=? ORDER BY name", (scope,)):
        checked = last.get(c.name)
        age = (today - datetime.fromisoformat(checked).date()).days if checked else None
        due = checked is None or (c.cadence_days is not None and age >= c.cadence_days)
        claim = live_lease(store, scope, c.name)
        out.append({"name": c.name, "kind": c.kind, "how": c.how, "role": c.role,
                    "cadence_days": c.cadence_days, "local_only": bool(c.local_only),
                    "note": c.note, "last_checked": checked, "days_since": age,
                    "last_by": last_by.get(c.name), "last_note": last_note.get(c.name),
                    "lessons": lessons_of(c), "due": due,
                    "claimed_by": claim["by"] if claim else None,
                    "claimed_until": claim["until"] if claim else None,
                    "lease": claim["id"] if claim else None,
                    "available": due and not claim})
    return out


# ---------------------------------------------------------- shared scopes


SCOPE_FORMAT = "kg-scope/1"


def _is_shared(store: Store, name: str) -> bool:
    row = store.db.execute("SELECT shared FROM watchlists WHERE name=?", (name,)).fetchone()
    return bool(row and row["shared"])


def scope_doc(store: Store, name: str) -> dict:
    """A scope as its dataset file holds it: the definition and every channel
    that is not local-only (D47l)."""
    rows = store.query("SELECT * FROM watchlists WHERE name=?", (name,))
    if not rows:
        raise ValueError(f"no scope {name!r}")
    w = rows[0]
    doc: dict[str, Any] = {"format": SCOPE_FORMAT, "name": w.name, "type": w.type}
    for key, col in (("where", "query"), ("ids", "ids"), ("props", "props")):
        value = json.loads(w.get(col) or "[]")
        if value:
            doc[key] = value
    if w.get("anchor"):
        doc["anchor"] = w.anchor
        doc["anchor_edges"] = json.loads(w.get("anchor_edges") or "[]")
    if w.get("criteria"):
        doc["criteria"] = w.criteria
    exclusions = json.loads(w.get("exclusions") or "[]")
    if exclusions:
        doc["exclusions"] = exclusions
    doc["channels"] = [
        {k: v for k, v in (("name", c.name), ("kind", c.kind), ("how", c.how),
                           ("role", c.role), ("cadence_days", c.cadence_days),
                           ("note", c.note), ("lessons", lessons_of(c) or None))
         if v is not None}
        for c in store.query("SELECT * FROM channels WHERE scope=? AND local_only=0 "
                             "ORDER BY name", (name,))]
    return doc


def _scope_file(dataset: Path, name: str) -> Path:
    return Path(dataset) / "scopes" / f"{name}.yaml"


def _dump(doc: dict) -> str:
    import yaml
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def _write_through(store: Store, schema: Schema | None, name: str) -> None:
    """A shared scope's file is its definition: a change made here is made there
    too, for a pull request to carry (D47l)."""
    if not _is_shared(store, name):
        return
    from .config import dataset_dir
    dataset = dataset_dir()
    if dataset is None:
        raise ValueError(f"scope {name!r} is shared, but this graph names no dataset "
                         "to write it to (analects.yaml `dataset:` or $ANALECTS_DATASET)")
    f = _scope_file(dataset, name)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_dump(scope_doc(store, name)))


def scope_share(store: Store, schema: Schema, name: str, dataset: Path | str | None, *,
                terms: list[str] | None = None) -> dict:
    """Write a scope into the dataset, where others can work in it (D47l).

    Local-only channels, and whatever they turned up, stay in this graph. A
    scope whose text mentions a private term, or whose anchor or members are
    kept local, is refused: its file would carry them out.
    """
    from .bundles import _dataset, _held, _local_ids
    from .who import NAME
    path = _dataset(dataset)
    sc = scope_get(store, schema, name)
    if not NAME.match(name):
        raise ValueError(f"{name!r} cannot be a file name: a shared scope's name is "
                         "lower case, digits, '.', '_' or '-'")
    local = _local_ids(store)
    kept = [i for i in [sc["anchor"], *sc["ids"]] if i and i in local]
    if kept:
        raise ValueError(f"scope {name!r} rests on rows kept local ({', '.join(kept)}); "
                         "sharing it would carry them out (D47f)")
    doc = scope_doc(store, name)
    text = _dump(doc)
    hits = [t for t in (terms or []) if str(t).strip() and str(t).lower() in text.lower()]
    if hits:
        raise ValueError(f"nothing shared: scope {name!r} mentions terms your analects.yaml marks "
                         f"private (private_terms): {', '.join(hits)}")
    f = _scope_file(path, name)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    store.db.execute("UPDATE watchlists SET shared=1 WHERE name=?", (name,))
    store.commit()
    history = _attach_history(store, name, _held(path)[0])
    local_channels = [c.name for c in store.query(
        "SELECT name FROM channels WHERE scope=? AND local_only=1 ORDER BY name", (name,))]
    return {"scope": name, "file": str(f), "channels": [c["name"] for c in doc["channels"]],
            "local_channels": local_channels, **history}


def _attach_history(store: Store, name: str, held: set[str]) -> dict:
    """The scope's sweep log that no bundle carries: rows recorded before the log
    travelled (schema 8), and rows kept back while the scope was not shared from
    changesets the dataset already holds. Sharing gathers what may leave into one
    changeset, owned by whoever shares it, for the next export (D47m)."""
    local_channels = {c.name for c in store.query(
        "SELECT name FROM channels WHERE scope=? AND local_only=1", (name,))}
    q = store.db.execute

    def stranded(cs: str | None) -> bool:
        return cs is None or cs in held

    sweeps, mixed = [], []
    for r in q("SELECT id, checked, changeset_id FROM sweeps WHERE scope=? AND local_only=0",
               (name,)):
        if not stranded(r["changeset_id"]):
            continue
        looked = {i["channel"] for i in json.loads(r["checked"])}
        (mixed if looked & local_channels else sweeps).append(r["id"])
    candidates = [r["id"] for r in q("SELECT id, changeset_id FROM candidates WHERE scope=? "
                                     "AND local_only=0", (name,))
                  if stranded(r["changeset_id"])]
    dispositions = [r["id"] for r in q(
        "SELECT d.id, d.changeset_id FROM dispositions d JOIN candidates c "
        "ON c.id = d.candidate_id WHERE c.scope=? AND c.local_only=0", (name,))
        if stranded(r["changeset_id"])]
    # a sweep that also looked at a local-only channel names it: it stays here
    for id_ in mixed:
        q("UPDATE sweeps SET local_only=1 WHERE id=?", (id_,))
    if sweeps or candidates or dispositions:
        cs_id = store.new_changeset(f"history of {name}", scope=name)
        for table, ids in (("sweeps", sweeps), ("candidates", candidates),
                           ("dispositions", dispositions)):
            for id_ in ids:
                q(f"UPDATE {table} SET changeset_id=? WHERE id=?", (cs_id, id_))
        store.close_changeset(cs_id)
    store.commit()
    return {"history": {"sweeps": len(sweeps), "candidates": len(candidates),
                        "dispositions": len(dispositions)},
            "kept_local_sweeps": len(mixed)}


def scope_problems(doc: Any, schema: Schema, filename: str | None = None) -> list[str]:
    """What is wrong with a scope file, for `analects bundle verify` (D47l)."""
    if not isinstance(doc, dict):
        return ["not a mapping"]
    out = []
    name = doc.get("name")
    if not name:
        out.append("no name")
    elif filename and filename != f"{name}.yaml":
        out.append(f"names itself {name!r} but is filed as {filename}")
    type_name = doc.get("type")
    fields: set[str] = set()
    try:
        spec = schema.entity(type_name)
        fields = set(spec.properties) | set(spec.edges)
    except Exception:
        out.append(f"type {type_name!r} is not in the dataset's packs")
    if fields:
        for clause in doc.get("where") or []:
            try:
                field = parse_where(clause)[0]
            except ValueError as exc:
                out.append(f"where {clause!r}: {exc}")
                continue
            if field not in fields:
                out.append(f"where {clause!r}: {type_name} has no {field!r}")
    if not (doc.get("where") or doc.get("ids") or doc.get("anchor")):
        out.append("no members: it needs where, ids or anchor")
    if doc.get("anchor") and not doc.get("anchor_edges"):
        out.append("an anchor needs anchor_edges")
    seen = set()
    for ch in doc.get("channels") or []:
        cname = (ch or {}).get("name")
        if not cname:
            out.append("a channel with no name")
            continue
        if cname in seen:
            out.append(f"channel {cname!r} twice")
        seen.add(cname)
        if ch.get("kind") not in KINDS:
            out.append(f"channel {cname!r}: kind must be one of {', '.join(KINDS)}")
        if ch.get("role", "discovery") not in ROLES:
            out.append(f"channel {cname!r}: role must be one of {', '.join(ROLES)}")
    return out


def load_scope_files(store: Store, dataset: Path) -> list[dict]:
    """Take the dataset's scopes into this graph (D47l). The file is the
    definition: shared channels are replaced by name, and one the file no longer
    lists is dropped. Local-only channels are this graph's, and never touched."""
    import yaml
    out = []
    folder = Path(dataset) / "scopes"
    for f in sorted(folder.glob("*.yaml")) if folder.exists() else []:
        doc = yaml.safe_load(f.read_text()) or {}
        name = doc.get("name") or f.stem
        before = store.db.execute("SELECT * FROM watchlists WHERE name=?", (name,)).fetchone()
        was = "new" if before is None else ("shared" if before["shared"] else "replaced")
        before_doc = scope_doc(store, name) if before else None
        store.db.execute(
            "INSERT OR REPLACE INTO watchlists(name, type, query, ids, props, created_at, "
            "anchor, anchor_edges, criteria, exclusions, shared) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
            (name, doc.get("type"), json.dumps(doc.get("where") or []),
             json.dumps(doc.get("ids") or []), json.dumps(doc.get("props") or []),
             before["created_at"] if before else utcnow(), doc.get("anchor"),
             json.dumps(doc.get("anchor_edges") or []), doc.get("criteria"),
             json.dumps(doc.get("exclusions") or [])))
        listed = []
        for ch in doc.get("channels") or []:
            listed.append(ch["name"])
            held = store.db.execute("SELECT id, local_only, created_at FROM channels "
                                    "WHERE scope=? AND name=?", (name, ch["name"])).fetchone()
            if held and held["local_only"]:
                continue                # your own channel of that name stays yours
            store.db.execute(
                "INSERT OR REPLACE INTO channels(id, scope, name, kind, how, role, "
                "cadence_days, local_only, note, created_at, lessons) "
                "VALUES (?,?,?,?,?,?,?,0,?,?,?)",
                (held["id"] if held else new_id("channel"), name, ch["name"], ch.get("kind"),
                 ch.get("how"), ch.get("role", "discovery"), ch.get("cadence_days"),
                 ch.get("note"), held["created_at"] if held else utcnow(),
                 json.dumps(ch["lessons"], ensure_ascii=False) if ch.get("lessons")
                 else None))
        marks = ",".join("?" for _ in listed) or "''"
        dropped = store.db.execute(
            f"DELETE FROM channels WHERE scope=? AND local_only=0 AND name NOT IN ({marks})",
            (name, *listed)).rowcount
        out.append({"scope": name, "was": was, "channels": len(listed),
                    "dropped_channels": dropped,
                    "changed": scope_doc(store, name) != before_doc})
    store.commit()
    return out


# --------------------------------------------------------------- coverage


def add_coverage(store: Store, schema: Schema, *, scope: str, count: int,
                 from_event: str, qualifier: str | None = None, as_of: str | None = None,
                 changeset_id: str | None = None):
    """Stage "the set is N" as a cited statement (D45b)."""
    from .writes import WriteResult
    if not store.query("SELECT name FROM watchlists WHERE name=?", (scope,)):
        raise WriteError(f"no scope {scope!r}")
    if int(count) < 0:
        raise WriteError("a count cannot be negative")
    event = _require_event(store, from_event)
    cs_id = changeset_id or store.open_changeset()
    id_ = new_id("coverage")
    store.insert("coverage", {
        "id": id_, "scope": scope, "count": int(count), "qualifier": qualifier,
        "as_of": as_of, "event_id": event.id, "changeset_id": cs_id,
        "status": "staged", "created_at": utcnow(), "merged_at": None})
    return WriteResult(id_, "coverage", [])


def coverage_rows(store: Store, scope: str, *, staged: bool = False) -> list[dict]:
    status = "status IN ('merged','staged')" if staged else "status='merged'"
    out = []
    for c in store.query(f"SELECT * FROM coverage WHERE scope=? AND {status} "
                         "ORDER BY created_at", (scope,)):
        event = store.get("events", c.event_id)
        source = store.get("sources", event.source_id) if event else None
        out.append({"id": c.id, "count": c.count, "qualifier": c.qualifier,
                    "as_of": c.as_of or (source.published_at if source else None),
                    "status": c.status, "source": source.domain if source else None,
                    "url": source.url_raw if source else None,
                    "quote": event.quote if event else None})
    return out


# ------------------------------------------------------------- candidates


def _key(name: str) -> str:
    return normalise_text(name)


def _latest_disposition(store: Store, candidate_id: str) -> Row | None:
    rows = store.query("SELECT * FROM dispositions WHERE candidate_id=? "
                       "ORDER BY created_at DESC LIMIT 1", (candidate_id,))
    return rows[0] if rows else None


def candidate_list(store: Store, scope: str, *, open_only: bool = False) -> list[dict]:
    out = []
    for c in store.query("SELECT * FROM candidates WHERE scope=? ORDER BY created_at",
                         (scope,)):
        d = _latest_disposition(store, c.id)
        disposition = d.disposition if d else "open"
        if open_only and disposition in FINAL:
            continue
        out.append({"id": c.id, "name": c.name, "channel": c.channel, "url": c.url,
                    "note": c.note, "local_only": bool(c.local_only),
                    "fields": json.loads(c.get("fields") or "{}"),
                    "disposition": disposition,
                    "entity_id": d.entity_id if d else None,
                    "rule": d.rule if d else None, "why": d.why if d else None,
                    "decided_by": f"{d.actor} via {d.surface}" if d else None})
    return out


#: What a candidate's disposition says about an outside list: found (we hold it),
#: out of scope (the list counts something the scope does not), or not yet.
HELD = ("matched", "added")
OUT_OF_SCOPE = ("excluded", "duplicate")


def list_recall(store: Store, scope: str) -> list[dict]:
    """How much of each channel's names the scope holds (D59).

    An outside list — a newsroom's map, a tracker, a consultant's report — is a
    channel whose names became candidates. Every name ends in a disposition, so
    what share of the list we hold is a count, not a judgement: names matched to
    a member or added as one, out of the names the scope says it covers (all of
    them, less those excluded by a rule or found to be duplicates). What is
    `unsourced` counts against us: we looked, and no primary page says it.
    """
    by: dict[str, dict] = {}
    for c in candidate_list(store, scope):
        row = by.setdefault(c["channel"] or "(no channel)", {
            "channel": c["channel"] or "(no channel)", "names": 0,
            **{d: 0 for d in DISPOSITIONS}})
        row["names"] += 1
        row[c["disposition"]] += 1
    out = []
    for row in by.values():
        in_scope = row["names"] - sum(row[d] for d in OUT_OF_SCOPE)
        held = sum(row[d] for d in HELD)
        out.append({**row, "in_scope": in_scope, "held": held,
                    "recall": round(held / in_scope, 3) if in_scope else None})
    return sorted(out, key=lambda r: (-r["names"], r["channel"]))


def render_recall(row: dict) -> str:
    parts = ", ".join(f"{row[d]} {d}" for d in ("matched", "added", "excluded",
                                                   "duplicate", "unsourced", "open")
                      if row[d])
    share = (f"{row['held']} of {row['in_scope']} in scope held: "
             f"{row['recall']:.0%}" if row["recall"] is not None else "none in scope")
    return f"{row['channel']}: {row['names']} name(s) — {parts} ({share})"


def _dispose(store: Store, candidate_id: str, disposition: str, *,
             entity_id: str | None = None, rule: str | None = None,
             why: str | None = None, actor: str | None = None,
             surface: str | None = None, changeset_id: str | None = None,
             who=None) -> None:
    who = who or store.current_who()
    # part of someone's work, so it travels in their changeset's bundle (D47m)
    changeset_id = changeset_id or store.open_changeset(who=who)
    store.db.execute(
        "INSERT INTO dispositions(id, candidate_id, disposition, entity_id, rule, why, "
        "actor, surface, created_at, contributor, agent, changeset_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (new_id("disposition"), candidate_id, disposition, entity_id, rule, why,
         actor or declared_actor(), surface or "api", utcnow(), who.handle, who.agent,
         changeset_id))
    store.commit()


def candidate_add(store: Store, schema: Schema, scope: str, name: str, *,
                  channel: str | None = None, url: str | None = None,
                  note: str | None = None, fields: dict | None = None,
                  sweep_id: str | None = None, actor: str | None = None,
                  surface: str | None = None, cfg: Config | None = None,
                  member: str | None = None, same_as: str | None = None,
                  why: str | None = None, excluded: dict | None = None,
                  changeset_id: str | None = None, who=None) -> dict:
    """Record what a channel pointed at, and decide what can be decided by rule.

    `same_as` is the researcher saying this is a candidate already recorded under
    another name ("Starcloud satellite" for "Starcloud-1"), which name-matching
    alone cannot see.

    `member` is the researcher saying which member this is, when a post names a
    site in its own words ("the new 900 MW campus in Abilene") that no resolver
    would match. It is taken only if it names a current member, and the decision
    says whose word it rests on (`why`, when a machine matched it: "its
    application is held for it").

    `excluded` is `{"rule", "why"}` from a finder that can tell by rule what a
    scope's fields cannot: a search hit that is a condition discharged is not a
    proposal (D64). The rule must be one the scope declares, or nothing is
    recorded.

    - seen before under this scope, decided or not: nothing new is written, and
      the earlier candidate is returned — that is what stops rediscovery;
    - a member already: matched;
    - fields that fall under a machine-checkable exclusion: excluded, by that rule;
    - anything else: open, for the researcher.
    """
    from .resolve import find
    cfg = cfg or load_config()
    sc = scope_get(store, schema, scope)
    if excluded and excluded.get("rule") not in [x["rule"] for x in sc["exclusions"]]:
        raise WriteError(f"{scope} declares no exclusion {excluded.get('rule')!r}: add it "
                         "with analects scope add --exclude, or leave the candidate open")
    local = False
    if channel:
        ch = store.query("SELECT * FROM channels WHERE scope=? AND name=?", (scope, channel))
        local = bool(ch and ch[0].local_only)

    earlier_ones = candidate_list(store, scope)
    for earlier in earlier_ones:
        if _key(earlier["name"]) == _key(name) or (
                same_as and _key(earlier["name"]) == _key(same_as)):
            # decided or still open, it is the same candidate: seen again, not new.
            # A researcher who now says which member an open one is settles it;
            # a decided one stays as it was decided.
            if member and earlier["disposition"] == "open":
                member_id = _current_member(store, schema, scope, member, cfg)
                if member_id:
                    who = who or store.current_who()
                    _dispose(store, earlier["id"], "matched", entity_id=member_id,
                             why=why or f"the researcher identified it as {member}",
                             actor=actor, surface=surface, who=who,
                             changeset_id=changeset_id or store.open_changeset(who=who))
                    earlier = next(c for c in candidate_list(store, scope)
                                   if c["id"] == earlier["id"])
            return {**earlier, "seen_before": True}
    looks_like = _looks_like(schema, sc["type"], name, earlier_ones, cfg)

    who = who or store.current_who()
    changeset_id = changeset_id or store.open_changeset(who=who)
    decide = dict(actor=actor, surface=surface, changeset_id=changeset_id, who=who)
    id_ = new_id("candidate")
    store.db.execute(
        "INSERT INTO candidates(id, scope, name, channel, url, note, sweep_id, local_only, "
        "fields, created_at, changeset_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (id_, scope, name, channel, url, note, sweep_id, int(local),
         json.dumps(fields or {}), utcnow(), changeset_id))
    store.commit()

    members, _ = scope_members(store, schema, scope, cfg=cfg)
    if member:
        member_id = _current_member(store, schema, scope, member, cfg)
        if member_id:
            _dispose(store, id_, "matched", entity_id=member_id,
                     why=why or f"the researcher identified it as {member}", **decide)
            return next(c for c in candidate_list(store, scope) if c["id"] == id_)
    if excluded:
        _dispose(store, id_, "excluded", rule=excluded["rule"], why=excluded.get("why"),
                 **decide)
        return next(c for c in candidate_list(store, scope) if c["id"] == id_)
    result = find(store, schema, name, sc["type"], fields=fields or {})
    matched = next((c for c in result.candidates
                    if c.entity_id in members and c.status == "match"), None)
    if matched:
        _dispose(store, id_, "matched", entity_id=matched.entity_id,
                 why=f"resolved by {matched.layer}", **decide)
    else:
        spec = schema.entity(sc["type"])
        allowed = set(spec.properties) | set(spec.edges)
        for x in sc["exclusions"]:
            ex = _exclusion(allowed, x["rule"])
            if ex.clause and ex.clause[0] in (fields or {}) and \
                    _clause_holds(ex.clause, (fields or {})[ex.clause[0]]):
                _dispose(store, id_, "excluded", rule=ex.rule,
                         why=f"{ex.clause[0]}={fields[ex.clause[0]]}", **decide)
                break
    out = next(c for c in candidate_list(store, scope) if c["id"] == id_)
    return {**out, "looks_like": looks_like} if looks_like else out


def _current_member(store: Store, schema: Schema, scope: str, ref: str,
                    cfg: Config | None) -> str | None:
    """The member `ref` names, if it names a current member of the scope."""
    try:
        entity_id = resolve_ref(store, schema, ref)
    except WriteError:
        return None
    members, _ = scope_members(store, schema, scope, cfg=cfg)
    return entity_id if entity_id in members else None


def _added_as(store: Store, schema: Schema, changeset_id: str, type_name: str,
              name: str) -> str | None:
    """The entity of the scope's type this run's documents created under `name`,
    read from the field that type is known by (a permit's title), if exactly one."""
    from .read import value_of
    spec = schema.entity(type_name)
    field_name = (spec.identity.name_fields or ["name"])[0]
    key = _key(name)
    made = [r.id for r in store.query(
                "SELECT id FROM entities WHERE changeset_id=? AND type=?",
                (changeset_id, type_name))
            if _key(value_of(store, schema, r.id, field_name, include_staged=True) or "")
            == key]
    return made[0] if len(made) == 1 else None


def _looks_like(schema: Schema, type_name: str, name: str, earlier: list[dict],
                cfg: Config) -> dict | None:
    """An earlier candidate whose name the resolver would propose as this one (D53).

    Rediscovery by exact name missed "Starcloud satellite" against "Starcloud-1".
    This is said, not decided: the researcher folds it in with `same_as`, or
    leaves it as the separate thing it is. Names numbered differently never count.
    """
    from rapidfuzz import fuzz

    from .resolve import counters, tokens
    spec = schema.entity(type_name)
    filler = {f.casefold() for f in spec.normalisation.filler}
    at = cfg.get("resolver", "propose_threshold", default=0.85)
    mine = " ".join(tokens(name, filler))
    best = None
    for e in earlier:
        theirs = " ".join(tokens(e["name"], filler))
        qn, cn = counters([name]), counters([e["name"]])
        if not mine or not theirs or (qn and cn and not (qn & cn)):
            continue
        score = fuzz.token_set_ratio(mine, theirs) / 100
        # one name's words all inside the other's, numbers aside: "Starcloud-1"
        # within "Starcloud satellite"
        words = [{t for t in x.split() if not t.isdigit()} for x in (mine, theirs)]
        inside = all(words) and (words[0] <= words[1] or words[1] <= words[0])
        if (score >= at or inside) and (best is None or score > best["score"]):
            best = {"id": e["id"], "name": e["name"], "score": round(score, 2)}
    return best


def _clause_holds(clause: tuple, value: Any) -> bool:
    _, op, expected = clause
    v = str(value).lower()
    if op == "in":
        return v in {e.lower() for e in expected}
    if op == "!=":
        return v != str(expected).lower()
    if op == "=":
        return v == str(expected).lower()
    if op == "~":
        return str(expected).lower() in v
    return False


def candidate_resolve(store: Store, schema: Schema, candidate_id: str, disposition: str, *,
                      entity: str | None = None, rule: str | None = None,
                      why: str | None = None, actor: str | None = None,
                      surface: str | None = None) -> dict:
    """Decide a candidate. Each decision is a new row; the latest one counts."""
    c = store.get("candidates", candidate_id)
    if c is None:
        raise WriteError(f"no candidate {candidate_id}")
    if disposition not in DISPOSITIONS:
        raise WriteError(f"disposition must be one of {', '.join(DISPOSITIONS)}")
    entity_id = resolve_ref(store, schema, entity) if entity else None
    if disposition in ("matched", "added", "duplicate") and not entity_id:
        raise WriteError(f"{disposition} needs the entity it is (--entity)")
    if disposition == "excluded":
        rules = [x["rule"] for x in scope_get(store, schema, c.scope)["exclusions"]]
        if rule not in rules:
            raise WriteError(
                f"an exclusion must name one of this scope's rules: "
                f"{'; '.join(rules) or 'none declared — add one with analects scope add --exclude'}")
    if disposition in ("excluded", "unsourced") and not why:
        raise WriteError(f"{disposition} needs --why: it is the only record of what "
                         "was looked at and not found, or not admitted")
    _dispose(store, candidate_id, disposition, entity_id=entity_id, rule=rule, why=why,
             actor=actor, surface=surface)
    return next(x for x in candidate_list(store, c.scope) if x["id"] == candidate_id)


# ------------------------------------------------------------------ leases

#: How long a claim holds when nobody says: long enough for one channel's sweep.
LEASE_HOURS = 4


def _now() -> datetime:
    return datetime.fromisoformat(utcnow())


def _holder(row) -> str:
    return (row["contributor"] or "unknown") + (f"/{row['agent']}" if row["agent"] else "")


def live_lease(store: Store, scope: str, channel: str) -> dict | None:
    """The claim on a channel that has not run out or been given back."""
    row = store.db.execute(
        "SELECT * FROM leases WHERE scope=? AND channel=? AND released_at IS NULL "
        "AND expires_at > ? ORDER BY claimed_at DESC LIMIT 1",
        (scope, channel, utcnow())).fetchone()
    return _lease_json(row) if row else None


def _lease_json(row) -> dict:
    return {"id": row["id"], "scope": row["scope"], "channel": row["channel"],
            "by": _holder(row), "claimed_at": row["claimed_at"],
            "until": row["expires_at"], "released_at": row["released_at"]}


def sweep_claim(store: Store, schema: Schema, scope: str, channel: str, *,
                hours: float | None = None, researcher: str | None = None,
                lease: str | None = None) -> dict:
    """Say you are sweeping a channel, so nothing else in this graph does (D47n).

    The lease is held by the researcher the channel's brief names — the same
    name the sweep is recorded under, so recording it gives the lease back. A
    live lease refuses every other claim, the same person's included: two
    sessions run by one person are both that person. Renew one by its id.
    """
    from .who import WhoError, acting_as
    scope_get(store, schema, scope)
    if not store.query("SELECT id FROM channels WHERE scope=? AND name=?", (scope, channel)):
        known = ", ".join(c["name"] for c in channels(store, scope)) or "none"
        raise WriteError(f"no channel {channel!r} on {scope}. Known: {known}")
    hours = LEASE_HOURS if hours is None else float(hours)
    if hours <= 0:
        raise WriteError("a lease runs for a positive number of hours")
    try:
        who = acting_as(store.current_who(), researcher or channel)
    except WhoError as exc:
        raise WriteError(f"researcher: {exc}") from exc
    return take_lease(store, scope, channel, who, hours=hours, lease=lease, what="swept")


def take_lease(store: Store, scope: str, channel: str, who, *, hours: float,
               lease: str | None = None, what: str = "worked on") -> dict:
    """Claim (scope, channel) for `who`, or renew a lease by its id. Check and
    write happen under one write lock, so of several writers exactly one wins —
    a hosted peer's requests included (D47n, D51c)."""
    from datetime import timedelta
    from .who import signed_in_as
    until = (_now() + timedelta(hours=hours)).isoformat()
    session = (signed_in_as() or (None, None))[1]
    with store.immediate():
        held = live_lease(store, scope, channel)
        if held:
            if lease != held["id"]:
                raise WriteError(
                    f"{scope}/{channel} is being {what} by {held['by']} until "
                    f"{held['until'][:16].replace('T', ' ')} (lease {held['id']}). Leave it, "
                    f"wait for the lease to run out, or renew it with --lease {held['id']}")
            store.db.execute("UPDATE leases SET expires_at=? WHERE id=?", (until, held["id"]))
            renewed, id_ = True, held["id"]
        else:
            if lease:
                raise WriteError(f"no live lease {lease} on {scope}/{channel}")
            id_ = new_id("lease")
            store.db.execute(
                "INSERT INTO leases(id, scope, channel, contributor, agent, instance_id, "
                "claimed_at, expires_at, session) VALUES (?,?,?,?,?,?,?,?,?)",
                (id_, scope, channel, who.handle, who.agent, store.instance_id(), utcnow(),
                 until, session))
            renewed = False
    return {**_lease_json(store.db.execute("SELECT * FROM leases WHERE id=?",
                                           (id_,)).fetchone()), "renewed": renewed}


def sweep_release(store: Store, scope: str, channel: str, *,
                  lease: str | None = None) -> dict:
    """Give a claim back. Someone else's needs its id: proof you meant it."""
    from .who import acting_as
    held = live_lease(store, scope, channel)
    if not held:
        raise WriteError(f"nobody holds {scope}/{channel}")
    mine = str(acting_as(store.current_who(), channel))
    if lease != held["id"] and held["by"] != mine:
        raise WriteError(f"{scope}/{channel} is held by {held['by']} (lease {held['id']}); "
                         f"pass --lease {held['id']} to release it anyway")
    store.db.execute("UPDATE leases SET released_at=? WHERE id=?", (utcnow(), held["id"]))
    store.commit()
    return {**held, "released": True}


def _release_for_sweep(store: Store, scope: str, checked: list[str], who,
                       sweep_id: str) -> tuple[list[str], list[str]]:
    """A recorded sweep gives back its researcher's leases on what it checked;
    one it checked under someone else's lease is recorded all the same, and said."""
    released, warnings = [], []
    for channel in checked:
        held = live_lease(store, scope, channel)
        if not held:
            continue
        if held["by"] == str(who):
            store.db.execute("UPDATE leases SET released_at=?, sweep_id=? WHERE id=?",
                             (utcnow(), sweep_id, held["id"]))
            released.append(channel)
        else:
            warnings.append(f"{channel} was claimed by {held['by']} until "
                            f"{held['until'][:16].replace('T', ' ')}: two sweeps of it "
                            "may now overlap")
    store.commit()
    return released, warnings


# ------------------------------------------------------------------ sweeps


def sweep_record(store: Store, schema: Schema, scope: str, results: dict, *,
                 actor: str | None = None, surface: str | None = None,
                 cfg: Config | None = None) -> dict:
    """Record one run: where it looked, what it found, and what it taught.

    `results` is what a researcher returns (D45d), or what the recorder made of
    a research run's report (D55). Every key is optional:

    - `checked`: `[{"channel", "note"}]`, each channel looked at, and what was
      covered and could not be read there — shown to the next run;
    - `candidates`: what the channels pointed at (`name`, `channel`, `url`,
      `note`, `fields`, `member`, `same_as`, `added_as` (the `entity_text` its
      documents created it under, so it is disposed `added`); and from a finder that can tell,
      `why` a member matched and `excluded`: `{"rule", "why"}`, D64);
    - `documents`: pages read, each through `check` into this run's changeset;
      one without text is fetched when analects.yaml says `fetch: record`;
    - `outcomes`: `[{"entity", "property", "outcome", "note"}]`, searches made
      for what we hold, `nothing_newer` and `unreachable` included (D49);
    - `leads`: `[{"text", "url", "entity"}]`, what the run saw and did not follow;
    - `lessons`: `[{"channel", "kind": "playbook"|"trap", "text"}]`, what it
      learnt about working a channel;
    - `new_channels`: `[{"name", "kind", "how", "role", "cadence_days"}]`;
    - `report` or `report_file`: the report as the researcher wrote it, kept
      with the sweep. It points at things; it is never evidence.
    - `run`: `{"usage": [...]}`, what the run used, one entry per model, as
      whoever ran it can tell (D60): counts, and how they are known — "not
      known" included. Kept with the sweep, never with a prompt or a transcript.

    Updates and new members arrive through `check` and `write`, so they meet the
    same rules as everything else. Everything is checked before anything is
    written: a lesson about a channel nobody added refuses the whole record.
    """
    from .refresh import RefreshError, check_outcomes, record_attempt
    cfg = cfg or load_config()
    rules = [x["rule"] for x in scope_get(store, schema, scope)["exclusions"]]
    for cand in results.get("candidates") or []:
        if cand.get("excluded") and cand["excluded"].get("rule") not in rules:
            raise WriteError(f"candidate {cand.get('name')!r} is excluded by a rule "
                             f"{scope} does not declare: {cand['excluded'].get('rule')!r}")
    known = {c["name"]: c for c in channels(store, scope)}
    new_channels = results.get("new_channels") or []
    for ch in new_channels:
        if not ch.get("name"):
            raise WriteError("a new channel needs a name")
        if ch.get("kind") not in KINDS:
            raise WriteError(f"new channel {ch['name']!r}: kind must be one of {', '.join(KINDS)}")
        if ch.get("role", "discovery") not in ROLES:
            raise WriteError(f"new channel {ch['name']!r}: role must be one of "
                             f"{', '.join(ROLES)}")
    will_know = set(known) | {ch["name"] for ch in new_channels}
    checked = results.get("checked") or []
    for item in checked:
        if item.get("channel") not in will_know:
            raise WriteError(f"{item.get('channel')!r} is not a channel of {scope}. "
                             f"Known: {', '.join(sorted(will_know)) or 'none'}")
    lessons = results.get("lessons") or []
    for lesson in lessons:
        if lesson.get("channel") not in will_know:
            raise WriteError(f"a lesson about {lesson.get('channel')!r}, which is not a "
                             f"channel of {scope}: add it in `new_channels` first")
        if lesson.get("kind") not in LESSON_KINDS:
            raise WriteError(f"a lesson is one of {', '.join(LESSON_KINDS)}, "
                             f"not {lesson.get('kind')!r}")
        if not str(lesson.get("text") or "").strip():
            raise WriteError(f"a lesson about {lesson['channel']} has no text")
    try:
        outcomes = check_outcomes(store, schema, results.get("outcomes") or [])
    except RefreshError as exc:
        raise WriteError(str(exc)) from exc
    leads = list(results.get("leads") or [])
    lead_entities: list[str | None] = []
    for lead in leads:
        if not str(lead.get("text") or "").strip():
            raise WriteError("a lead needs its text: what was seen and not followed")
        entity = None
        if lead.get("entity"):
            try:
                entity = resolve_ref(store, schema, lead["entity"])
            except (WriteError, KeyError) as exc:
                raise WriteError(f"lead names no entity we hold: {lead['entity']!r}") from exc
        lead_entities.append(entity)
    for skip in results.get("skipped") or []:
        if not skip.get("url") or not str(skip.get("why") or "").strip():
            raise WriteError("a skipped page needs its url and why it was not recorded "
                             "(a pointer only, a duplicate of another page, out of scope)")
    run = results.get("run") or {}
    if not isinstance(run, dict) or set(run) - {"usage"}:
        raise WriteError('run is {"usage": [...]}: what the run used, one entry per model')
    from .usage import check_usage, record_usage
    disclosed = check_usage(run["usage"]) if run.get("usage") else None
    report = results.get("report")
    if report is None and results.get("report_file"):
        report = Path(results["report_file"]).read_text()
    # every URL the report cites goes somewhere; one nothing took is kept as a
    # lead, so it is followed next time rather than lost (D56)
    from .report import account
    accounted = account(results, report) if report else None
    for left in (accounted or {}).get("left_over", []):
        leads.append({"text": f"cited in the report, not recorded: {left['line']}",
                      "url": left["url"]})
        lead_entities.append(None)

    actor = actor or declared_actor()
    surface = surface or "api"
    # The researcher who ran the sweep stages as an agent of whoever records it,
    # in a changeset of its own: its work — where it looked, what it found, what
    # it staged — is reviewed and travels as one piece (D47b, D47m).
    from .who import WhoError, acting_as
    try:
        who = acting_as(store.current_who(), results.get("researcher"))
    except WhoError as exc:
        raise WriteError(f"researcher: {exc}") from exc
    if who.agent:
        actor = "agent" if actor == "unknown" else actor
    by = f"{who.handle}/{who.agent}" if who.agent else who.handle

    added_channels = []
    for ch in new_channels:
        channel_add(store, scope, ch["name"], kind=ch["kind"], how=ch.get("how"),
                    role=ch.get("role", "discovery"), cadence_days=ch.get("cadence_days"),
                    local_only=bool(ch.get("local_only")), note=ch.get("note"))
        added_channels.append(ch["name"])
    if added_channels:
        known = {c["name"]: c for c in channels(store, scope)}

    found: dict[str, int] = {}
    for cand in results.get("candidates") or []:
        found[cand.get("channel") or ""] = found.get(cand.get("channel") or "", 0) + 1
    # the label travels with the changeset, so it names only channels that may
    channels_run = ", ".join(i["channel"] for i in checked
                             if not known[i["channel"]]["local_only"])
    cs_id = store.new_changeset(f"sweep {scope}" + (f": {channels_run}" if channels_run else ""),
                                scope=scope, who=who)

    # A sweep over local-only and shared channels is two records, so the one
    # naming a local channel can stay here without rewriting the other (D47m).
    sweep_ids: dict[bool, str] = {}
    for local in (False, True):
        part = [i for i in checked if known[i["channel"]]["local_only"] == local]
        if not part and (local or any(known[i["channel"]]["local_only"] for i in checked)):
            continue
        sweep_ids[local] = new_id("sweep")
        store.db.execute(
            "INSERT INTO sweeps(id, scope, checked, actor, surface, note, created_at, "
            "contributor, agent, changeset_id, local_only, report) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (sweep_ids[local], scope,
             json.dumps([{"channel": i["channel"], "found": found.get(i["channel"], 0),
                          "note": i.get("note")} for i in part]),
             actor, surface, results.get("note"), utcnow(), who.handle, who.agent, cs_id,
             int(local), report))
        report = None                   # kept once, on the first record
    store.commit()
    main_sweep = sweep_ids.get(False) or sweep_ids[True]
    usage_ids = record_usage(
        store, scope, disclosed, changeset_id=cs_id, who=who, sweep_id=main_sweep,
        about=cs_id, label="sweep" + (f": {channels_run}" if channels_run else ""),
        local_only=False not in sweep_ids) if disclosed else []

    def sweep_of(cand: dict) -> str:
        ch = known.get(cand.get("channel") or "")
        return sweep_ids.get(bool(ch and ch["local_only"]), main_sweep)

    warnings_added: list[str] = []
    recorded = [candidate_add(store, schema, scope, c["name"], channel=c.get("channel"),
                              url=c.get("url"), note=c.get("note"),
                              fields=c.get("fields"), sweep_id=sweep_of(c), actor=actor,
                              surface=surface, cfg=cfg, member=c.get("member"),
                              same_as=c.get("same_as"), why=c.get("why"),
                              excluded=c.get("excluded"), changeset_id=cs_id, who=who)
                for c in results.get("candidates") or []]
    # a page read with nothing in it to record is counted, and writes nothing
    from .polite import Visit
    visit = Visit(store, cfg)
    documents = [_record_document(store, schema, d, cfg=cfg, changeset_id=cs_id, visit=visit)
                 if d.get("mentions") else {"url": d.get("url"), "nothing_recorded": True}
                 for d in results.get("documents") or []]
    # a candidate the researcher documented as a new site is added as the entity
    # its documents created, so the list's count follows without a second step
    scope_type = scope_get(store, schema, scope)["type"]
    for given, rec in zip(results.get("candidates") or [], recorded):
        if not given.get("added_as"):
            continue
        # what is stored now, not this entry's snapshot: another entry for the
        # same candidate may have decided it since (D67b)
        stored = next(c for c in candidate_list(store, scope) if c["id"] == rec["id"])
        if stored["disposition"] != "open":
            rec.update(stored)
            continue
        made = _added_as(store, schema, cs_id, scope_type, given["added_as"])
        if made:
            _dispose(store, rec["id"], "added", entity_id=made,
                     why=f"the researcher documented it as {given['added_as']}",
                     actor=actor, surface=surface, changeset_id=cs_id, who=who)
            rec.update(next(c for c in candidate_list(store, scope) if c["id"] == rec["id"]))
        else:
            warnings_added.append(f"{given['name']}: added_as {given['added_as']!r} "
                                  "names no site this run's documents created")
    # a grid reference quoted from a document places its site: derived, in this
    # run's changeset, for the same review (D58)
    from .geo import locate
    gridded = [r.entity_id for r in store.query(
        "SELECT DISTINCT entity_id FROM claims WHERE changeset_id=? AND "
        "property='grid_reference'", (cs_id,))]
    located = locate(store, schema, gridded, changeset_id=cs_id) if gridded else []
    # and a council or an address quoted for a site places it in its nation, by
    # the pack's place lists, so a site found on an operator's page belongs (D59)
    from .geo import place
    addressed = [r.entity_id for r in store.query(
        "SELECT DISTINCT entity_id FROM claims WHERE changeset_id=? AND "
        "property IN ('planning_authority', 'address')", (cs_id,))]
    located += place(store, schema, addressed, changeset_id=cs_id) if addressed else []
    # a cited page that could not be read is a search that came up empty (D55)
    searches = outcomes + [o for d in documents for o in d.pop("unreachable", [])]
    for o in searches:
        record_attempt(store, o, who=who, changeset_id=cs_id, sweep_id=main_sweep)
    store.commit()
    from .notes import defer
    deferred = []
    for lead, entity in zip(leads, lead_entities):
        text = " ".join(str(lead["text"]).split())
        r = defer(store, text=text, reason="unread_source", source_url=lead.get("url"),
                  entity_id=entity, changeset_id=cs_id)
        deferred.append({"id": r.id, "text": text, "entity": entity,
                         "reused": bool(getattr(r, "reused", False))})
    learnt = [channel_learn(store, scope, l["channel"], kind=l["kind"], text=l["text"], by=by)
              for l in lessons]
    released, warnings = _release_for_sweep(store, scope, [i["channel"] for i in checked],
                                            who, main_sweep)
    warnings += warnings_added
    if store.changeset_empty(cs_id):
        store.close_changeset(cs_id)        # nothing waits on a decision
    counts: dict[str, int] = {}
    for o in searches:
        counts[o["outcome"]] = counts.get(o["outcome"], 0) + 1
    return {"sweep_id": main_sweep, "changeset": cs_id,
            "checked": [i["channel"] for i in checked],
            "candidates": recorded, "documents": documents, "released": released,
            "outcomes": counts, "leads": deferred,
            "lessons": [l for l in learnt if l["kept"]],
            "new_channels": added_channels, "report": bool(results.get("report")
                                                           or results.get("report_file")),
            "report_account": accounted,
            "usage": len(usage_ids) if disclosed else None,
            **({"located": located} if located else {}),
            "warnings": warnings}


def import_list(store: Store, schema: Schema, scope: str, channel: str,
                rows: list[dict[str, str]], *, name_col: str,
                fields: dict[str, str] | None = None,
                compare: dict[str, str] | None = None, url: str | None = None,
                how: str | None = None, actor: str | None = None,
                surface: str | None = None, cfg: Config | None = None) -> dict:
    """Record another organisation's list as candidates on a channel of its own (D67c).

    Each row is a candidate, through the same path a sweep's candidates take, so
    matching, exclusion by rule and "seen before" all apply. `fields` carries
    columns into the candidate (`{"Country": "country"}`), for the scope's
    exclusions to read. `compare` names columns whose value is checked against
    what we hold for a matched member; one that differs is kept as a lead on the
    member — what the list says is a pointer, never evidence (D59).
    """
    cfg = cfg or load_config()
    fields, compare = fields or {}, compare or {}
    header = list(rows[0]) if rows else []
    for col in [name_col, *fields, *compare]:
        if col not in header:
            raise WriteError(f"no column {col!r}; the file has {', '.join(header) or 'none'}")
    kept = [r for r in rows if str(r.get(name_col) or "").strip()]
    if not kept:
        raise WriteError(f"no row has a value in the column {name_col!r}")
    known = {c["name"] for c in channels(store, scope)}
    new = [] if channel in known else [{
        "name": channel, "kind": "list", "role": "discovery",
        "how": how or "an outside list, imported from a file"}]
    cands = [{"name": " ".join(str(r[name_col]).split()), "channel": channel, "url": url,
              "fields": {prop: str(r[col]).strip() for col, prop in fields.items()
                         if str(r.get(col) or "").strip()}}
             for r in kept]
    out = sweep_record(store, schema, scope, {
        "new_channels": new,
        "checked": [{"channel": channel, "note": f"{len(kept)} row(s) imported from a file"}],
        "candidates": cands}, actor=actor, surface=surface, cfg=cfg)
    from .notes import defer
    from .read import value_of
    spec = schema.entity(scope_get(store, schema, scope)["type"])
    from .privacy import local_channels
    local = channel in local_channels(store, scope)
    differs = []
    for row, cand in zip(kept, out["candidates"]):
        # a site we hold, whether the list matched it or it was found through it
        if cand["disposition"] not in ("matched", "added") or not cand.get("entity_id"):
            continue
        for col, prop in compare.items():
            listed = str(row.get(col) or "").strip()
            if not listed:
                continue
            held = value_of(store, schema, cand["entity_id"], prop)
            if held is not None and _listed_value(spec, prop, listed) == \
                    str(held).casefold():
                continue
            text = f"{channel} says {prop} is {listed!r}; we hold {held if held is not None else 'nothing'}"
            # in the import's own changeset, so the sweep is reviewed as one piece
            store.reopen_changeset(out["changeset"])
            r = defer(store, text=text, reason="unread_source", source_url=url,
                      entity_id=cand["entity_id"], changeset_id=out["changeset"])
            if local and not r.reused:
                # a private list's words stay in this graph, as its candidates do
                from .bundles import keep_local
                keep_local(store, [r.id], why=f"a lead from the local-only list {channel}")
            differs.append({"entity": cand["entity_id"], "name": cand["name"],
                            "property": prop, "listed": listed, "held": held,
                            "lead": r.id})
    store.commit()
    # what the resolver would propose for each name still open: for a person to
    # decide with `analects candidate resolve`, never decided here (hard rule 4)
    from .resolve import find
    members, _ = scope_members(store, schema, scope, cfg=cfg)
    proposals = []
    for cand in out["candidates"]:
        if cand["disposition"] != "open":
            continue
        result = find(store, schema, cand["name"], spec.name, fields=cand.get("fields") or {})
        best = next((c for c in result.candidates
                     if c.entity_id in members and c.status in ("propose", "near_miss")), None)
        if best:
            proposals.append({"candidate": cand["id"], "name": cand["name"],
                              "entity": best.entity_id, "entity_name": best.name,
                              "status": best.status, "score": round(best.score, 2)})
    return {**out, "differs": differs, "proposals": proposals}


def _listed_value(spec, prop: str, listed: str) -> str:
    """A list's value in the pack's words: an enum's value, or one its phrases
    name ("Under construction" is construction), else the value as written."""
    p = spec.prop(prop)
    text = listed.casefold()
    values = list(getattr(p, "values", None) or [])
    if text in values:
        return text
    if re.search(r"\b(not|non|no|never|un)\b|\bun-|\bnon-", text):
        return text             # "Not approved" says the opposite of "approved"
    for value, phrases in (getattr(p, "value_phrases", None) or {}).items():
        if any(text == ph.casefold() or ph.casefold() in text for ph in phrases):
            return value
    return text


def _record_document(store: Store, schema: Schema, doc: dict, *,
                     cfg: Config | None = None, changeset_id: str | None = None,
                     visit=None) -> dict:
    """One document a researcher read: triage it, then stage what it supports (D46c).

    The same path a person takes by hand — `analects check`, read the verdicts, `analects write`
    — so a quote that is not in the text is refused here exactly as it would be
    there, and the write policy still decides what waits. One batch per document:
    a document that fails takes nothing else down with it.
    """
    from .check import CheckError, check
    from .fetch import RECORD, FetchError, fetch_allowed
    from .ops import OpsError, run_ops
    cfg = cfg or load_config()
    out: dict[str, Any] = {"url": doc.get("url")}
    try:
        text = doc.get("text")
        if text is None and doc.get("text_file"):
            text = Path(doc["text_file"]).read_text()
        if not text and doc.get("url") and fetch_allowed(cfg, RECORD):
            # the researcher never saw analects: the recorder reads the page it cited,
            # and the quote is checked against that page, never the report (D55)
            from .polite import Unread, Visit
            from .report import _open_listing
            # one visit for the whole sweep, so documents on one server are
            # spaced, not fetched back to back (D58)
            visit = visit or Visit(store, cfg)
            try:
                why = visit.refusal(doc["url"])
                if why:
                    raise Unread(why)
                _open_listing(store, doc["url"], cfg, visit)
                text = visit.ask(doc["url"], raw=False, logged=True)
                out["fetched"] = True
            except (FetchError, Unread) as exc:
                out["error"] = str(exc)
                out["unreachable"] = _unreachable(store, schema, doc, str(exc))
                return out
        if not text:
            raise CheckError("a document needs the text you read: `text` or `text_file`"
                             " (or `fetch: record` in analects.yaml, so analects reads it)")
        result = check(store, schema, text=text, url=doc["url"],
                       source_type=doc["source_type"], mentions=doc.get("mentions") or [],
                       published_at=doc.get("published_at"), publisher=doc.get("publisher"),
                       text_file=doc.get("text_file"), cfg=cfg)
        out["verdicts"] = {v: sum(1 for i in result.items if i.verdict == v)
                           for v in sorted({i.verdict for i in result.items})}
        out["refused"] = [{"mention": i.mention.get("entity_text"), "why": i.detail}
                          for i in result.items if i.verdict == "refused"]
        if result.ops:
            out["staged"] = run_ops(store, schema, result.ops,
                                    changeset_id=changeset_id).counts()
    except (CheckError, OpsError, KeyError, OSError) as exc:
        out["error"] = str(exc)
    return out


def _unreachable(store: Store, schema: Schema, doc: dict, why: str) -> list[dict]:
    """A cited page that could not be read, as a search that came up empty for
    each entity and property it was cited for — so the next run is told."""
    out, seen = [], set()
    for m in doc.get("mentions") or []:
        prop = m.get("property") or m.get("edge")
        try:
            entity = resolve_ref(store, schema, m.get("entity_text") or "", m.get("type"))
        except (WriteError, KeyError, ValueError):
            continue
        if not prop or (entity, prop) in seen:
            continue
        seen.add((entity, prop))
        first = why.split(". ")[0]
        out.append({"entity": entity, "property": prop, "outcome": "unreachable",
                    "note": first if doc.get("url") and first.startswith(doc["url"])
                    else f"{doc.get('url')}: {first}"})
    return out


def sweep_plan(store: Store, schema: Schema, scope: str, *, cfg: Config | None = None,
               on: date | None = None) -> dict[str, Any]:
    """Everything a researcher needs to run one sweep, as data (D45d)."""
    cfg = cfg or load_config()
    sc = scope_get(store, schema, scope)
    members, excluded = scope_members(store, schema, scope, cfg=cfg, on=on)
    sb = build_set_brief(store, schema, scope, members, sc["props"], cfg=cfg, on=on)
    from .relations import entity_label
    anchor = entity_label(store, sc["anchor"], schema) if sc["anchor"] else None

    # A source counts the anchor's whole set; the scope may hold some of it out by
    # a rule. Those are found, not missing, so they count against the gap.
    known = len(members) + len(excluded)
    coverage = []
    for c in coverage_rows(store, scope):
        coverage.append({**c, "members": len(members), "held_out": len(excluded),
                         "gap": max(c["count"] - known, 0)})
    return {
        "scope": {**sc, "anchor_label": anchor},
        "members": [{"id": b.view.entity.id, "name": b.view.name(),
                     "attention": b.attention} for b in sb.briefs],
        "worklist": [{"id": b.view.entity.id, "name": b.view.name(),
                      "attention": b.attention} for b in sb.worklist],
        "excluded_members": [{"id": i, "name": entity_label(store, i, schema), "rule": r}
                             for i, r in excluded],
        "channels": channels(store, scope, on=on),
        "open_candidates": candidate_list(store, scope, open_only=True),
        # what stayed OUT, and why — a matched or added candidate is a member
        "decided_candidates": [c for c in candidate_list(store, scope)
                               if c["disposition"] in ("excluded", "unsourced",
                                                       "duplicate")],
        "coverage": coverage,
        "recall": list_recall(store, scope),
        "footprint": _footprint_line(store, scope),
        "gaps": _gap_summary(store, schema, members, cfg=cfg, on=on),
        "evidence_rules": EVIDENCE_RULES,
    }


def _footprint_line(store: Store, scope: str) -> dict | None:
    """What the scope's runs disclosed they used, in brief (D60)."""
    if not store.db.execute("SELECT 1 FROM usage WHERE scope=? LIMIT 1", (scope,)).fetchone():
        return None
    from .footprint import footprint
    fp = footprint(store, scope)
    return {"runs": fp["coverage"]["runs"], "disclosed": fp["coverage"]["disclosed"],
            "energy_wh": fp["total"]["energy_wh"]}


def _gap_summary(store: Store, schema: Schema, members: list[str], *,
                 cfg: Config | None = None, on: date | None = None) -> list[dict]:
    """What the members lack, counted per rule (D48b): where the sweep can help."""
    from .gaps import gap_report
    report = gap_report(store, schema, members, cfg=cfg, on=on)
    return [{"rule": r["rule"], "count": r["count"], "severity": r["severity"]}
            for r in report["rules"]]


#: What a researcher hands back (D46b, D46c). Stated in the brief itself, so a
#: researcher that has never seen the skill still returns something recordable.
RESULTS_SHAPE = {
    "checked": [{"channel": "<this channel>", "note": "<what you covered, and what you could not read>"}],
    "candidates": [{"name": "<the site as the source names it>", "channel": "<this channel>",
                    "url": "<where you saw it>",
                    "fields": {"country": "<ISO code: US, GB>",
                               "region": "<state, province, or UK nation>",
                               "county": "<US county, where it applies>",
                               "planning_authority": "<UK council, where it applies>"},
                    "note": "<one line: what the source says>",
                    "member": "<the member it already is, or null>",
                    "same_as": "<a candidate already recorded for the same thing, or null>",
                    "added_as": "<the entity_text you gave it in documents, when it is a "
                                "new site, or null>"}],
    "documents": [{"url": "<the primary document>", "source_type": "<press_release | official_record | reporting | …>",
                   "published_at": "<YYYY-MM-DD>", "text_file": "<file you saved the whole page text to>",
                   "mentions": [{"entity_text": "<the member or new site>", "type": "<entity type>",
                                 "property": "<a property; for a relation leave this out "
                                             "and give edge instead>",
                                 "edge": "<for a relation only: developer | operator | "
                                         "owner | …; leave this out for a property>",
                                 "value": "<the value as the source states it, its bound or "
                                          "range kept ('up to 225', '20-100', 'about 200'); "
                                          "or the other entity for an edge>",
                                 "note": "<prose for the reviewer: what the value does not "
                                         "say (IT load or grid?). It is not stored with the "
                                         "claim, so never put a figure here>",
                                 "locator": "<where in the document>",
                                 "quote": "<the exact words, copied from the text>"}]}],
    "leads": [{"text": "<something seen and not followed>", "url": "<where>"}],
    "lessons": [{"channel": "<this channel>", "kind": "<playbook | trap>",
                 "text": "<what you learnt about working it>"}],
    # what the run used, as far as whoever ran it can tell (D60)
    "run": {"usage": [USAGE_SHAPE]},
}


def sweep_brief(store: Store, schema: Schema, scope: str, channel: str, *,
                cfg: Config | None = None, on: date | None = None,
                claim: bool = False, hours: float | None = None,
                researcher: str | None = None) -> dict[str, Any]:
    """One channel's brief: everything a researcher needs, and nothing else (D46b).

    This is the prompt, as data. Before it existed, whoever ran a sweep wrote it
    by hand each time, and what they had learned about the channel — the endpoint,
    the naming convention, the traps — stayed in that prompt.
    """
    from .fetch import reading_rules
    cfg = cfg or load_config()
    row = store.query("SELECT * FROM channels WHERE scope=? AND name=?", (scope, channel))
    if not row:
        known = ", ".join(c["name"] for c in channels(store, scope)) or "none"
        raise ValueError(f"no channel {channel!r} on {scope}. Known: {known}")
    # the fan-out path: claim the channel and hand its brief to a researcher in
    # one step, so two researchers are never given the same one (D47n)
    lease = sweep_claim(store, schema, scope, channel, hours=hours,
                        researcher=researcher) if claim else None
    plan = sweep_plan(store, schema, scope, cfg=cfg, on=on)
    live = next(c for c in plan["channels"] if c["name"] == channel)

    spec = schema.entity(plan["scope"]["type"])
    template = next((t for t in spec.discovery if t.name == channel), None)
    # A brief is handed to a researcher. For a shared channel nothing kept local
    # goes into it; a local-only channel's brief is for the person's own agent,
    # and says so at the top (D47f, D55).
    from .privacy import withheld
    local = bool(row[0].local_only)
    hidden = set() if local else withheld(store)

    def mine(c: dict) -> bool:
        return local or (c["id"] not in hidden and not c["local_only"])

    members = [{**m, **_member_facts(store, schema, m["id"], cfg=cfg)}
               for m in plan["members"] if m["id"] not in hidden]
    # Only the decisions that bear on this channel: its own (or the scope's, made
    # by hand), and any elsewhere that looks like a name still open here. The
    # rest are counted, not listed: a register's discharged conditions are
    # noise to a newsroom's researcher (D67d). Rediscovery by name is still
    # stopped when the sweep is recorded.
    decided = [c for c in plan["decided_candidates"] if mine(c)]
    open_here = [c for c in plan["open_candidates"] if mine(c) and c["channel"] == channel]
    elsewhere = [c for c in decided if c["channel"] not in (channel, None)]
    # every one that looks like an open name, not only the closest
    alike = {e["id"] for o in open_here for e in elsewhere
             if _looks_like(schema, plan["scope"]["type"], o["name"], [e], cfg)}
    decided_here = [c for c in decided
                    if c["channel"] in (channel, None) or c["id"] in alike]
    brief = {
        "local_only": local,
        "scope": plan["scope"], "channel": {
            **live,
            "playbook": template.playbook if template else None,
            "traps": list(template.traps) if template else [],
            "evidence": template.evidence if template else None,
            "applies_when": template.applies_when if template else None,
        },
        "members": members,
        "excluded_members": [m for m in plan["excluded_members"] if m["id"] not in hidden],
        "already_decided": [{"name": c["name"], "disposition": c["disposition"],
                             "rule": c.get("rule"), "why": c.get("why")}
                            for c in decided_here],
        "decided_elsewhere": len(decided) - len(decided_here),
        "open_candidates": [c for c in plan["open_candidates"] if mine(c)],
        "coverage": plan["coverage"],
        "evidence_rules": EVIDENCE_RULES + reading_rules(cfg)[0],
        # The researcher is recorded as an agent named for its channel, so what it
        # stages is its own changeset (D47b) — or as the agent named here, which a
        # shared dataset must list (D47g)
        "results_shape": {"researcher": researcher or channel,
                          **with_source_types(RESULTS_SHAPE, schema)},
        "do_not": ["write to the graph", reading_rules(cfg)[1],
                   "quote a search-result snippet or a summary as if you had read the page"],
        "lease": lease,
    }
    if not local:
        from .research import _refuse_private
        _refuse_private(brief, f"the brief for {scope} {channel}", cfg)
    return brief


def _member_facts(store: Store, schema: Schema, entity_id: str, *,
                  cfg: Config | None = None) -> dict:
    """The few current values a researcher needs to recognise a member."""
    view = get_entity(store, schema, entity_id, cfg=cfg)
    out = {}
    for prop in ("country", "region", "county", "locality", "status"):
        st = view.state.get(prop)
        if st and st.current:
            out[prop] = st.current.stored.get("value")
    return out


def render_sweep_brief(brief: dict) -> str:
    sc, ch = brief["scope"], brief["channel"]
    lines = (["LOCAL ONLY: keep this on this machine — it names material you keep "
              "local; do not paste it into an outside service", ""]
             if brief.get("local_only") else [])
    lines.append(f"Sweep one channel of the scope {sc['name']}: {ch['name']} "
                 f"[{ch['kind']}, {ch['role']}]")
    lease = brief.get("lease")
    if lease:
        lines.append(f"claimed for {lease['by']} until {lease['until'][:16].replace('T', ' ')}"
                     f" (lease {lease['id']}); recording the sweep gives it back")
    elif ch.get("claimed_by"):
        lines.append(f"CLAIMED by {ch['claimed_by']} until "
                     f"{ch['claimed_until'][:16].replace('T', ' ')}: someone is sweeping "
                     "this channel now")
    lines += ["",
             f"WHO BELONGS: {sc.get('criteria') or 'see the membership rule'}"]
    for x in sc["exclusions"]:
        lines.append(f"  excluded: {x['rule']}" + ("" if x["machine"] else "  (judgement)"))
    lines += ["", f"THE CHANNEL: {ch['how']}"]
    if ch.get("applies_when"):
        lines.append(f"  applies to: {ch['applies_when']}")
    if ch.get("last_checked"):
        lines.append(f"  last checked {ch['last_checked'][:10]}"
                     + (f" by {ch['last_by']}" if ch.get("last_by") else "")
                     + f" ({ch['days_since']} days ago); report only what is new since then")
    else:
        lines.append("  never checked: cover its whole history")
    if ch.get("playbook"):
        lines += ["", "HOW:", *[f"  {l}" for l in ch["playbook"].strip().splitlines()]]
    if ch.get("traps"):
        lines += ["", "WHAT GOES WRONG:", *[f"  - {t}" for t in ch["traps"]]]
    if ch.get("lessons"):
        lines += ["", "LEARNT SINCE, by earlier runs:",
                  *[f"  - {l['kind']} ({l.get('at') or '?'}): {l['text']}"
                    for l in ch["lessons"]]]
    if ch.get("last_note"):
        lines += ["", f"THE LAST RUN SAID: {ch['last_note']}"]
    if ch.get("evidence"):
        lines += ["", f"WHAT COUNTS AS EVIDENCE HERE: {ch['evidence']}"]

    lines += ["", f"MEMBERS ({len(brief['members'])}) — a candidate that is one of these "
                  "is not new; say which in `member`:"]
    for m in brief["members"]:
        where = ", ".join(str(m[k]) for k in ("locality", "county", "region", "country")
                          if m.get(k))
        lines.append(f"  {m['name']}" + (f"  ({where})" if where else ""))
    for m in brief["excluded_members"]:
        lines.append(f"  - {m['name']}: held out by {m['rule']}")
    if brief["already_decided"] or brief.get("decided_elsewhere"):
        lines += ["", "ALREADY DECIDED — do not report these again under a new name:"]
        for c in brief["already_decided"]:
            lines.append(f"  {c['name']}: {c['disposition']}"
                         f"{' — ' + c['rule'] if c.get('rule') else ''}")
        if brief.get("decided_elsewhere"):
            n = brief["decided_elsewhere"]
            lines.append(f"  … and {n} other{'s' if n != 1 else ''} decided on other "
                         "channels (a name seen before is recognised when you record it)")
    if brief["open_candidates"]:
        lines += ["", "OPEN, still unplaced — a document that settles one is worth more "
                      "than a new name:"]
        for c in brief["open_candidates"]:
            lines.append(f"  {c['name']}  ({c['channel'] or '?'})")
    if brief["coverage"]:
        for c in brief["coverage"]:
            lines.append(f"\nHOW MANY THERE SHOULD BE: {c['source']} says {c['count']}"
                         f"{' ' + c['qualifier'] if c.get('qualifier') else ''}"
                         f"; the scope has {c['members']}")

    lines += ["", "THE RULES:", *[f"  - {r}" for r in brief["evidence_rules"]],
              "", "DO NOT: " + "; ".join(brief["do_not"]),
              "", "RETURN exactly this JSON (drop keys you have nothing for):",
              json.dumps(brief["results_shape"], indent=1)]
    return "\n".join(lines)


def render_sweep_plan(plan: dict) -> str:
    sc = plan["scope"]
    lines = [f"scope {sc['name']}  [{sc['type']}]"
             + ("  shared: the dataset's file is its definition" if sc.get("shared") else "")]
    if sc.get("anchor_label"):
        lines.append(f"  members: any current {', '.join(sc['anchor_edges'])} edge to "
                     f"{sc['anchor_label']}"
                     + (f", where {' and '.join(sc['where'])}" if sc["where"] else ""))
    elif sc["where"]:
        lines.append(f"  members: where {' and '.join(sc['where'])}")
    if sc.get("criteria"):
        lines.append(f"  criteria: {sc['criteria']}")
    for x in sc["exclusions"]:
        lines.append(f"  excludes: {x['rule']}" + ("" if x["machine"] else "  (judgement)"))

    lines.append(f"\n{len(plan['members'])} member(s)"
                 + (f", {len(plan['excluded_members'])} held out by an exclusion"
                    if plan["excluded_members"] else ""))
    for m in plan["members"]:
        lines.append(f"  {m['name']}" + (f"  (attention {m['attention']})"
                                          if m["attention"] else ""))
    for m in plan["excluded_members"]:
        lines.append(f"  - {m['name']}  excluded: {m['rule']}")

    if plan["coverage"]:
        lines.append("\ncoverage")
        for c in plan["coverage"]:
            qual = f" {c['qualifier']}" if c.get("qualifier") else ""
            has = f"the scope has {c['members']}" + (
                f" and holds {c['held_out']} out by a rule" if c["held_out"] else "")
            gap = (f" — {has}: at least {c['gap']} not found" if c["gap"]
                   else f" — {has}")
            lines.append(f"  {c['source']} ({c['as_of'] or 'undated'}): {c['count']}{qual}{gap}")
    else:
        lines.append("\ncoverage: no source states how many there should be "
                     "(`analects coverage add` when one does)")

    if plan.get("recall"):
        lines.append("\nfound against each channel's names (D59)")
        for r in plan["recall"]:
            lines.append("  " + render_recall(r))
    if plan.get("footprint"):
        from .footprint import span
        f = plan["footprint"]
        lines.append(f"\nmade with {f['runs']} run(s), {f['disclosed']} with token counts: "
                     f"est. {span(f['energy_wh'])} (`analects footprint {sc['name']}`, D60)")

    lines.append("\nchannels")
    if not plan["channels"]:
        lines.append("  none — nothing says where to look (`analects scope channel add`)")
    for c in plan["channels"]:
        when = (f"last {c['last_checked'][:10]}, {c['days_since']}d ago"
                + (f" by {c['last_by']}" if c.get("last_by") else "")
                if c["last_checked"] else "never checked")
        every = f", every {c['cadence_days']}d" if c["cadence_days"] else ""
        claimed = (f"claimed by {c['claimed_by']} until "
                   f"{c['claimed_until'][11:16]}" if c.get("claimed_by") else "")
        flags = [f for f in ("DUE" if c["due"] else "", claimed,
                             "local only" if c["local_only"] else "") if f]
        lines.append(f"  {c['name']}  [{c['kind']}, {c['role']}{every}]  {when}"
                     + (f"  {' · '.join(flags)}" if flags else ""))
        if c.get("how"):
            lines.append(f"      {c['how']}")

    if plan["open_candidates"]:
        lines.append("\nopen candidates")
        for c in plan["open_candidates"]:
            lines.append(f"  {c['id']}  {c['name']}  via {c['channel'] or '?'}"
                         + (f"  {c['url']}" if c.get("url") else ""))
    decided = [c for c in plan["decided_candidates"]]
    if decided:
        lines.append("\ndecided, not members")
        for c in decided:
            detail = c.get("rule") or c.get("why") or ""
            lines.append(f"  {c['name']}  {c['disposition']}"
                         + (f": {detail}" if detail else "")
                         + f"  ({c['decided_by']})")

    if plan.get("gaps"):
        serious = [g for g in plan["gaps"] if g["severity"] >= 2]
        shown = serious or plan["gaps"]
        lines.append("\ngaps: " + ", ".join(f"{g['rule']} {g['count']}" for g in shown[:6])
                     + (" …" if len(shown) > 6 else "")
                     + f"  (`analects gaps --scope {sc['name']}`)")
    if plan["worklist"]:
        lines.append("\nmembers needing attention: "
                     + ", ".join(f"{w['name']} ({w['attention']})"
                                 for w in plan["worklist"][:8])
                     + (" …" if len(plan["worklist"]) > 8 else ""))
    due = [c["name"] for c in plan["channels"] if c["available"]]
    busy = [c["name"] for c in plan["channels"] if c["due"] and not c["available"]]
    lines.append(f"\nnext: {len(due)} channel(s) due"
                 + (f" ({', '.join(due)})" if due else "")
                 + (f", {len(busy)} being swept ({', '.join(busy)})" if busy else "")
                 + f", {len(plan['open_candidates'])} open candidate(s)")
    return "\n".join(lines)
