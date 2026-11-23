"""`analects gaps`: everything missing, stale or suspect across a set, in one pass (D48b).

A brief says what one entity needs. A sweep of a hundred sites needs the other
view: how many are missing a county, which are stale for their status, which
figure is out of range. The rules are the ones the brief already applies, plus
what the pack expects of every entity of a type (D48), each with a stable id, so
a whole set can be counted per rule and worked down as a list.

Two things only make sense over a set:

- **Completeness against peers** (Wikidata's Recoin): a property most members
  hold is conspicuous where it is missing, with no rule written for it.
- **Coverage** (Wikidata's inteGraality): a grid of groups (a county, an
  operator) against properties, in which every cell names what is missing.

A **dismissal** ("not applicable here, because…") hides one finding on one
entity until that entity changes (OpenStreetMap's Osmose): a merged claim about
it after the dismissal brings the finding back, marked as having returned
(D48c). Dismissals travel with their changeset, so nobody is asked again.

Nothing here writes to the graph except a dismissal, and `--save`, which stores
a worklist as a watchlist.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from ..ids import new_id
from ..packs.loader import Schema
from .checks import Finding, contested, expectations, stale, verify
from .config import Config, load_config
from .read import get_entity
from .store import Store, clock_date, utcnow

#: A property held by at least this share of peers is conspicuous where missing.
PEER_SHARE = 0.6
#: Below this many peers, "most of them have it" means nothing.
MIN_PEERS = 5


class GapError(ValueError):
    pass


# ------------------------------------------------------------------ members


def members_of(store: Store, schema: Schema, *, scope: str | None = None,
               type_name: str | None = None, ids: list[str] | None = None,
               cfg: Config | None = None, on: date | None = None) -> tuple[str, list[str]]:
    """(label, entity ids) for a scope or watchlist, a type, or a list of ids."""
    from .identity import canonical
    if scope:
        from .brief import watch_members
        found, _ = watch_members(store, schema, scope, cfg=cfg, on=on)
        return scope, found
    if type_name:
        schema.entity(type_name)
        rows = [r["id"] for r in store.db.execute(
            "SELECT id FROM entities WHERE type=? AND status='merged' ORDER BY created_at, id",
            (type_name,))]
        return f"every {type_name}", [i for i in rows if canonical(store, i) == i]
    if ids:
        from .writes import resolve_ref
        return "the entities named", [resolve_ref(store, schema, i) for i in ids]
    raise GapError("say which entities: --scope, --set, --type or --ids")


# --------------------------------------------------------------- the report


@dataclass
class Issue:
    entity_id: str
    name: str
    finding: Finding
    dismissal: dict | None = None      # the dismissal that hides it, or that lapsed
    returned: bool = False             # dismissed once, and the entity has changed
    searched: dict | None = None       # a refresh looked and found nothing newer (D49)

    def json(self) -> dict:
        return {"entity": self.entity_id, "name": self.name, **self.finding.json(),
                "dismissal": self.dismissal, "returned": self.returned,
                "searched": self.searched}


def findings_for(store: Store, schema: Schema, view, cfg: Config, on: date) -> list[Finding]:
    """Every finding the brief would show about an entity, minus rumours and
    notes: what is stale, what needs verifying, what is contested, and what the
    pack expects and it lacks."""
    spec = schema.entity(view.type_name)
    relations = {**view.out_edges, **view.in_edges}
    return (verify(store, spec, view.entity.id, view.state, None, relations)
            + contested({**view.state, **relations})
            + stale(spec, view.state, on)
            + expectations(spec, view))


def _completeness(schema: Schema, views: list) -> dict[str, Finding]:
    """What each entity lacks that most of its peers have (Recoin)."""
    out: dict[str, Finding] = {}
    by_type: dict[str, list] = {}
    for v in views:
        by_type.setdefault(v.type_name, []).append(v)
    for type_name, group in by_type.items():
        if len(group) < MIN_PEERS:
            continue
        spec = schema.entity(type_name)
        skip = set(spec.identity.external_ids) | set(spec.identity.name_fields)
        fields = [n for n, p in spec.properties.items()
                  if n not in skip and not p.multi and p.temporal != "event"]
        fields += [e for e, spec_e in spec.edges.items()
                   if not spec_e.multi and not spec_e.is_alias and spec_e.temporal != "event"]

        def holds(v, f) -> bool:
            st = v.state.get(f) or v.out_edges.get(f) or v.in_edges.get(f)
            return bool(st and (st.current or st.values or st.periods))

        share = {f: sum(holds(v, f) for v in group) / len(group) for f in fields}
        common = {f: s for f, s in share.items() if s >= PEER_SHARE}
        for v in group:
            lacking = sorted(((f, s) for f, s in common.items() if not holds(v, f)),
                             key=lambda fs: (-fs[1], fs[0]))
            if not lacking:
                continue
            what = ", ".join(f"{f} ({s:.0%})" for f, s in lacking)
            score = sum(s for _, s in lacking) / len(lacking)
            out[v.entity.id] = Finding(
                "gap", ",".join(f for f, _ in lacking), rule="completeness", severity=1,
                text=f"missing what most {type_name}s here have: {what} "
                     f"(completeness gap {score:.2f})")
    return out


def _changed_since(store: Store, entity_id: str, when: str) -> bool:
    """Has anything about this entity been merged since `when`?"""
    from .identity import members
    ids = members(store, entity_id)
    marks = ",".join("?" for _ in ids)
    if store.db.execute(
            f"SELECT 1 FROM claims WHERE entity_id IN ({marks}) AND status='merged' "
            f"AND merged_at > ? LIMIT 1", (*ids, when)).fetchone():
        return True
    return store.db.execute(
        f"SELECT 1 FROM claims WHERE json_extract(value, '$.ref') = 1 AND status='merged' "
        f"AND json_extract(value, '$.value') IN ({marks}) AND merged_at > ? LIMIT 1",
        (*ids, when)).fetchone() is not None


def _dismissals(store: Store, entity_id: str) -> list[dict]:
    from .identity import members
    ids = members(store, entity_id)
    marks = ",".join("?" for _ in ids)
    rows = store.db.execute(
        f"SELECT * FROM dismissals WHERE entity_id IN ({marks}) ORDER BY created_at", ids)
    out = []
    for r in rows:
        by = (r["contributor"] or "unknown") + (f"/{r['agent']}" if r["agent"] else "")
        out.append({"id": r["id"], "rule": r["rule"], "property": r["property"],
                    "why": r["why"], "by": by, "at": r["created_at"],
                    "lapsed": _changed_since(store, entity_id, r["created_at"])})
    return out


def undismissed(store: Store, entity_id: str,
                findings: list[Finding]) -> tuple[list[Finding], int]:
    """The findings no live dismissal covers, and how many were hidden: what the
    brief shows, so a dismissed gap stops ranking an entity (D48c)."""
    live = [d for d in _dismissals(store, entity_id) if not d["lapsed"]]
    if not live:
        return findings, 0
    kept = [f for f in findings if not any(_covers(d, f) for d in live)]
    return kept, len(findings) - len(kept)


def _covers(d: dict, f: Finding) -> bool:
    return d["rule"] == f.rule and (not d["property"] or d["property"] == f.prop)


def _wanted(f: Finding, rules: list[str] | None, props: list[str] | None) -> bool:
    """`--rule expect` takes every expect.* rule; `--property county` takes a
    finding about county, alone or among others (`county,locality`)."""
    if rules and not any(f.rule == r or f.rule.startswith(r + ".") for r in rules):
        return False
    if props:
        about = set(f.prop.replace("|", ",").split(","))
        if not about & set(props):
            return False
    return True


def gap_report(store: Store, schema: Schema, ids: list[str], *, label: str = "",
               rules: list[str] | None = None, props: list[str] | None = None,
               include_dismissed: bool = False, cfg: Config | None = None,
               on: date | None = None) -> dict[str, Any]:
    from .refresh import last_attempts, searched
    cfg = cfg or load_config()
    on = on or clock_date()
    views = [get_entity(store, schema, i, cfg=cfg, on=on) for i in ids]
    peers = _completeness(schema, views)
    issues: list[Issue] = []
    hidden: list[Issue] = []
    for v in views:
        name = v.name()
        found = findings_for(store, schema, v, cfg, on)
        if v.entity.id in peers:
            found.append(peers[v.entity.id])
        dismissed = _dismissals(store, v.entity.id)
        tried = last_attempts(store, v.entity.id)
        for f in found:
            if not _wanted(f, rules, props):
                continue
            d = next((d for d in reversed(dismissed) if _covers(d, f)), None)
            issue = Issue(v.entity.id, name, f, d, returned=bool(d and d["lapsed"]),
                          searched=searched(store, v.entity.id, f.prop, tried)
                          if tried else None)
            if d and not d["lapsed"]:
                hidden.append(issue)
                if not include_dismissed:
                    continue
            issues.append(issue)

    by_rule: dict[str, dict] = {}
    for i in issues:
        r = by_rule.setdefault(i.finding.rule, {"rule": i.finding.rule, "count": 0,
                                                "severity": i.finding.severity,
                                                "properties": {}, "entities": []})
        r["count"] += 1
        r["severity"] = max(r["severity"], i.finding.severity)
        # completeness names several properties at once; count each of them
        for prop in i.finding.prop.split(","):
            r["properties"][prop] = r["properties"].get(prop, 0) + 1
        r["entities"].append(i.json())
    per_entity: dict[str, dict] = {}
    for i in issues:
        e = per_entity.setdefault(i.entity_id, {"id": i.entity_id, "name": i.name,
                                                "score": 0, "issues": []})
        # a finding a refresh searched and found nothing newer for still shows,
        # but no longer pushes its entity up the worklist (D49)
        e["score"] += 0 if i.searched else i.finding.severity
        e["issues"].append(i.json())
    return {
        "label": label, "members": len(ids), "on": on.isoformat(),
        "filters": {"rules": rules, "properties": props,
                    "include_dismissed": include_dismissed},
        "rules": sorted(by_rule.values(), key=lambda r: (-r["severity"], -r["count"], r["rule"])),
        "entities": sorted(per_entity.values(), key=lambda e: (-e["score"], e["name"])),
        "dismissed": [i.json() for i in hidden],
        "returned": [i.json() for i in issues if i.returned],
    }


def report_ids(report: dict) -> list[str]:
    """The entities a report lists, most in need first: a worklist."""
    return [e["id"] for e in report["entities"]]


# ----------------------------------------------------------------- coverage


def coverage(store: Store, schema: Schema, ids: list[str], by: str, *,
             props: list[str] | None = None, label: str = "", cfg: Config | None = None,
             on: date | None = None) -> dict[str, Any]:
    """A grid of groups (the values of `by`) against properties: how many hold
    each, and which do not (inteGraality)."""
    from .relations import entity_label
    cfg = cfg or load_config()
    views = [get_entity(store, schema, i, cfg=cfg, on=on) for i in ids]
    types = {v.type_name for v in views}
    if len(types) > 1:
        raise GapError(f"coverage compares one type at a time; these are {', '.join(sorted(types))}")
    if not views:
        return {"label": label, "by": by, "columns": [], "rows": []}
    spec = schema.entity(views[0].type_name)
    if by not in spec.properties and by not in spec.edges:
        raise GapError(f"{spec.name} has no property or edge {by!r}")
    if props:
        for p in props:
            if p not in spec.properties and p not in spec.edges:
                raise GapError(f"{spec.name} has no property or edge {p!r}")
        columns = list(props)
    else:
        skip = set(spec.identity.external_ids) | set(spec.identity.name_fields) | {by}
        columns = [n for n, p in spec.properties.items() if n not in skip and not p.multi
                   and p.temporal != "event"]
        columns += [e for e, s in spec.edges.items()
                    if not s.multi and not s.is_alias and s.temporal != "event"]

    def cell_value(v, f):
        st = v.state.get(f) or v.out_edges.get(f) or v.in_edges.get(f)
        if st and st.current:
            return st.current.stored
        # a set is held when it has any member (a person's houses, D66)
        return st.values[0].stored if st and st.values else None

    if not props:
        # a column nobody in the set holds, and no rule asks for, is only width
        named = {x.property for x in spec.expectations if x.property}
        named |= {e for x in spec.expectations for e in (x.any_of or [])}
        columns = [f for f in columns if f in named or any(cell_value(v, f) for v in views)]
    groups: dict[str, list] = {}
    for v in views:
        stored = cell_value(v, by)
        if stored is None:
            key = "(unknown)"
        elif stored.get("ref"):
            key = entity_label(store, stored["value"], schema)
        else:
            key = str(stored.get("value"))
        groups.setdefault(key, []).append(v)
    rows = []
    for key in sorted(groups, key=lambda k: (k == "(unknown)", k.lower())):
        members = groups[key]
        cells = {}
        for f in columns:
            missing = [v.entity.id for v in members if cell_value(v, f) is None]
            cells[f] = {"have": len(members) - len(missing), "total": len(members),
                        "missing": missing}
        rows.append({"group": key, "members": len(members), "cells": cells})
    totals = {f: {"have": sum(r["cells"][f]["have"] for r in rows), "total": len(views)}
              for f in columns}
    return {"label": label, "type": spec.name, "by": by, "columns": columns,
            "rows": rows, "totals": totals}


# --------------------------------------------------------------- dismissals


def dismiss(store: Store, schema: Schema, entity: str, rule: str, *, why: str,
            prop: str | None = None, cfg: Config | None = None,
            on: date | None = None) -> dict:
    """Say a finding does not apply to an entity, and why. Refused unless the
    entity has that finding now: a dismissal is an answer, not a pre-emption."""
    from .writes import WriteError, resolve_ref
    if not why or not why.strip():
        raise WriteError("say why it does not apply (--why): it is the only record "
                         "of the judgement")
    entity_id = resolve_ref(store, schema, entity)
    cfg = cfg or load_config()
    report = gap_report(store, schema, [entity_id], cfg=cfg, on=on, include_dismissed=True)
    current = [i for i in report["entities"][0]["issues"]] if report["entities"] else []
    match = [i for i in current if i["rule"] == rule and (not prop or i["property"] == prop)]
    if not match:
        from .relations import entity_label
        have = ", ".join(sorted({f"{i['rule']} ({i['property']})" for i in current})) or "none"
        raise WriteError(f"{entity_label(store, entity_id, schema)} has no {rule}"
                         + (f" on {prop}" if prop else "")
                         + f" finding to dismiss. It has: {have}")
    who = store.current_who()
    cs = store.open_changeset(who=who)
    id_ = new_id("dismissal")
    store.db.execute(
        "INSERT INTO dismissals(id, entity_id, rule, property, why, contributor, agent, "
        "changeset_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (id_, entity_id, rule, prop, why.strip(), who.handle, who.agent, cs, utcnow()))
    store.commit()
    return {"id": id_, "entity": entity_id, "rule": rule, "property": prop,
            "why": why.strip(), "hides": len(match)}


# ------------------------------------------------------------------- rules


def rules_of(schema: Schema, type_name: str | None = None) -> list[dict]:
    """What each type expects, and what else is checked (the constraints portal)."""
    out = []
    for name in ([type_name] if type_name else schema.concrete_types()):
        spec = schema.entity(name)
        rows = [{"rule": "expect.required", "severity": 2, "detail": p}
                for p, ps in spec.properties.items() if ps.required]
        for x in spec.expectations:
            detail = {
                "required_when": lambda: x.property
                + (f" while {', '.join(x.status)}" if x.status else ""),
                "requires_edge": lambda: " or ".join(x.any_of or []),
                "range": lambda: f"{x.property} in "
                + (f"{x.min:g}" if x.min is not None else "…") + "–"
                + (f"{x.max:g}" if x.max is not None else "…"),
                "status_freshness": lambda: ", ".join(f"{k} {v}d" for k, v in (x.days or {}).items()),
                "status_dated": lambda: "the date each stage happened"
                + (f", while {', '.join(x.status)}" if x.status else ""),
            }[x.rule]()
            if x.where:
                detail += f" where {x.where}"
            rows.append({"rule": f"expect.{x.rule}", "severity": x.severity,
                         "detail": detail, "note": x.note})
        rows += [{"rule": f"stale.{r.rule}", "severity": 2,
                  "detail": ", ".join(str(v) for v in (r.property, r.status, r.days) if v)}
                 for r in spec.stale_rules]
        maxed = [f"{p} {ps.max_age}d" for p, ps in spec.properties.items() if ps.max_age]
        if maxed:
            rows.append({"rule": "stale.max_age", "severity": 2, "detail": ", ".join(maxed)})
        out.append({"type": name, "rules": rows})
    return out


# ------------------------------------------------------------------ render


WORKLIST_SHOWN = 15


def render_report(r: dict, *, detail: bool = False) -> str:
    head = f"gaps in {r['label']} ({r['members']} entities)"
    if r["filters"]["rules"] or r["filters"]["properties"]:
        head += "  filtered: " + " ".join(
            [f"--rule {x}" for x in r["filters"]["rules"] or []]
            + [f"--property {x}" for x in r["filters"]["properties"] or []])
    lines = [head]
    if not r["rules"]:
        lines.append("nothing found." + (f" {len(r['dismissed'])} dismissed."
                                         if r["dismissed"] else ""))
        return "\n".join(lines)
    lines.append("\nby rule (most serious first):")
    for x in r["rules"]:
        top = ", ".join(f"{p} {n}" if n > 1 else p
                        for p, n in sorted(x["properties"].items(), key=lambda kv: -kv[1])[:4])
        lines.append(f"  [{x['severity']}] {x['rule']:<26} {x['count']:>4}   {top}")
    if detail:
        for x in r["rules"]:
            lines.append(f"\n{x['rule']}:")
            for e in x["entities"]:
                lines.append(f"  {e['entity']}  {e['name']}: {e['text']}"
                             + ("  (dismissed once; it has changed since)" if e["returned"]
                                else f"  (dismissed by {e['dismissal']['by']}: "
                                     f"“{e['dismissal']['why']}”)" if _hidden(e) else "")
                             + (f"  (searched {e['searched']['at'][:10]} by "
                                f"{e['searched']['by']}: "
                                f"{e['searched']['outcome'].replace('_', ' ')})"
                                if e.get("searched") else ""))
    else:
        lines.append("\nworklist (most in need first):")
        for n, e in enumerate(r["entities"][:WORKLIST_SHOWN], 1):
            rules = sorted({i["rule"] + (" (dismissed)" if _hidden(i) else "")
                            + (" (searched)" if i.get("searched") else "")
                            for i in e["issues"]})
            lines.append(f"  {n:>2}. {e['name']}  ({e['id']})  score {e['score']}: "
                         + ", ".join(rules))
        more = len(r["entities"]) - WORKLIST_SHOWN
        if more > 0:
            lines.append(f"  (+{more} more — `--json`, or narrow with --rule / --property)")
    for e in r["returned"]:
        d = e["dismissal"]
        lines.append(f"\nback: {e['name']} — {e['rule']} ({e['property']}) was dismissed by "
                     f"{d['by']} on {d['at'][:10]} (“{d['why']}”); the entity has changed since")
    if r["dismissed"] and r["filters"].get("include_dismissed"):
        lines.append(f"\n{len(r['dismissed'])} finding(s) shown although dismissed:")
        for e in r["dismissed"]:
            d = e["dismissal"]
            lines.append(f"  {e['name']} — {e['rule']} ({e['property']}): dismissed by "
                         f"{d['by']} on {d['at'][:10]}, “{d['why']}”")
    elif r["dismissed"]:
        lines.append(f"\n{len(r['dismissed'])} finding(s) dismissed and not shown "
                     "(`--include-dismissed`)")
    return "\n".join(lines)


def _hidden(issue: dict) -> bool:
    """A finding a live dismissal covers (shown only when asked for)."""
    d = issue.get("dismissal")
    return bool(d and not d["lapsed"])


def render_coverage(c: dict) -> str:
    if not c["columns"]:
        return "nothing to cover."
    cols = c["columns"]
    width = max([len(r["group"]) for r in c["rows"]] + [len(c["by"]), 5])
    lines = [f"coverage of {c['label']} by {c['by']} ({c['type']})",
             f"{c['by']:<{width}}  {'n':>3}  " + "  ".join(f"{col[:12]:>12}" for col in cols)]

    def pct(have, total):
        return f"{have}/{total}".rjust(12) if total else " " * 12

    for r in c["rows"]:
        lines.append(f"{r['group']:<{width}}  {r['members']:>3}  "
                     + "  ".join(pct(r["cells"][col]["have"], r["cells"][col]["total"])
                                 for col in cols))
    lines.append(f"{'all':<{width}}  {sum(r['members'] for r in c['rows']):>3}  "
                 + "  ".join(pct(c["totals"][col]["have"], c["totals"][col]["total"])
                             for col in cols))
    return "\n".join(lines)


def render_rules(rows: list[dict]) -> str:
    lines = []
    for t in rows:
        lines.append(f"{t['type']}")
        for x in t["rules"]:
            lines.append(f"  [{x['severity']}] {x['rule']:<26} {x['detail']}")
            if x.get("note"):
                lines.append(f"      {x['note']}")
    return "\n".join(lines)
