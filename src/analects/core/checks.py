"""What needs attention on an entity: stale values and things to verify.

Staleness is built in, not an expression language (D13): packs select and
configure three rules.

    max_age            always on: the best source for the current value is older
                       than the property allows (counted from the SOURCE's date,
                       not from when anyone last looked — a value researched today
                       from a two-year-old filing is stale the moment it lands,
                       and saying so is the point, D18d, D33f)
    projection_passed  a projected date has passed and nothing has confirmed it
    status_dwell       an entity has sat in one status for too long

Verification items come from the claims engine (unverified updates, a current
value nothing supports well, conflicting records) and from the status timeline:
a forward skip is normal, but a step BACKWARD, or any move out of a terminal
status, needs checking (D13). Nothing here refuses a write; it only reports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from ..packs.loader import EntitySpec
from .claims import PropertyState
from .scoring import days_old, effective_date
from .store import Store, clock_date
from .values import date_bounds, parse_date, render_value


@dataclass
class Finding:
    kind: str           # stale | verify | contested | rumour | gap
    prop: str
    text: str
    #: a stable id for the check that found it, so a whole set can be counted per
    #: rule and a finding dismissed by name (D48b): `stale.max_age`, `expect.range`…
    rule: str = ""
    severity: int = 2   # 1 minor, 2 worth doing, 3 probably wrong

    def json(self) -> dict:
        return {"kind": self.kind, "property": self.prop, "text": self.text,
                "rule": self.rule, "severity": self.severity}


def _conf(value) -> str:
    return f"{value.score:.2f}, {value.independent_sources} source" + \
        ("s" if value.independent_sources != 1 else "")


# ------------------------------------------------------------------ staleness


def stale(spec: EntitySpec, state: dict[str, PropertyState], on: date,
          props: set[str] | None = None) -> list[Finding]:
    out: list[Finding] = []
    rules = {r.rule: r for r in spec.stale_rules}
    status_prop = _status_property(spec)
    status_now = _current(state.get(status_prop)) if status_prop else None
    fresh_by_status = {st_: (days, x) for x in spec.expectations
                       if x.rule == "status_freshness" for st_, days in (x.days or {}).items()}

    for name, st in state.items():
        if props and name not in props:
            continue
        # max_age — always on, unless the pack sets a limit for the status the
        # entity is in (D48): an operating site's status is not stale at 120 days
        if st.current and name == status_prop and fresh_by_status and \
                status_now in fresh_by_status:
            limit, rule_ = fresh_by_status[status_now]
            age = days_old(st.current.newest_recorded, on)
            if age > limit:
                out.append(Finding("stale", name, rule="expect.status_freshness",
                                   severity=rule_.severity, text=
                                   f"{name}: the best source for {status_now} is {age} "
                                   f"days old (wants one under {limit} while "
                                   f"{status_now}) \u2014 look for a newer one"))
        elif st.current and st.spec.max_age:
            age = days_old(st.current.newest_recorded, on)
            if age > st.spec.max_age:
                out.append(Finding("stale", name, rule="stale.max_age", text=
                                   f"{name}: the best source for "
                                   f"{render_value(st.current.stored)} is {age} days "
                                   f"old (wants one under {st.spec.max_age}) \u2014 "
                                   f"look for a newer one"))

        # projection_passed — built in for every date projection (D7)
        for projection in st.projections:
            when = _date_value(projection.stored)
            if when is None or when >= on or st.current is not None:
                continue
            rule = next((r for r in spec.stale_rules if r.rule == "projection_passed"
                         and r.property == name), None)
            if rule and rule.while_status and status_now not in rule.while_status:
                continue
            out.append(Finding("stale", name, rule="stale.projection_passed", text=
                               f"{name}: expected {render_value(projection.stored)}, which "
                               f"has passed with nothing confirming it"))

    # status_dwell — pack-configured
    for rule in spec.stale_rules:
        if rule.rule != "status_dwell":
            continue
        prop = rule.property or status_prop
        if props and prop not in props:
            continue
        st = state.get(prop)
        if not st or not st.current or st.current.stored.get("value") != rule.status:
            continue
        since = min(effective_date(e.claim) for e in st.current.evidence)
        dwell = days_old(since, on)
        if rule.days and dwell > rule.days:
            out.append(Finding("stale", prop, rule="stale.status_dwell", text=
                               f"{prop}: {rule.status} for {dwell} days "
                               f"(expected to move on within {rule.days})"))
    return out


# -------------------------------------------------------------- expectations


def expectations(spec: EntitySpec, view, props: set[str] | None = None) -> list[Finding]:
    """What the pack expects of every entity of this type and this one lacks
    (D48): a required field, a field required in its status, an edge to someone
    responsible, a value inside its plausible range. Freshness by status is a
    staleness rule and lives in `stale`. Nothing here refuses a write."""
    from .brief import _matches, parse_where
    state = view.state
    edges = {**view.out_edges, **view.in_edges}
    status_prop = _status_property(spec)
    status_now = _current(state.get(status_prop)) if status_prop else None
    out: list[Finding] = []

    def has(field: str) -> bool:
        st = state.get(field) or edges.get(field)
        return bool(st and (st.current or st.values or st.events or st.periods))

    for name, prop in spec.properties.items():
        if prop.required and (not props or name in props) and not has(name):
            out.append(Finding("gap", name, rule="expect.required", severity=2,
                               text=f"{name}: missing, and every {spec.name} needs one"))
    for x in spec.expectations:
        if x.rule == "status_freshness":
            continue
        if x.status and status_now not in x.status:
            continue
        if x.where and not _matches(view, parse_where(x.where)):
            continue
        why = ""        # the rule's note is shown once, by `analects gaps rules`
        if x.rule == "required_when":
            if props and x.property not in props:
                continue
            if not has(x.property):
                when = f" while {status_now}" if x.status else ""
                out.append(Finding("gap", x.property, rule="expect.required_when",
                                   severity=x.severity,
                                   text=f"{x.property}: missing{when}{why}"))
        elif x.rule == "requires_edge":
            if props and not set(x.any_of) & props:
                continue
            if not any(has(e) for e in x.any_of):
                out.append(Finding("gap", "|".join(x.any_of), rule="expect.requires_edge",
                                   severity=x.severity,
                                   text=f"no {', '.join(x.any_of[:-1])} or {x.any_of[-1]} "
                                        f"is named{why}"))
        elif x.rule == "range":
            if props and x.property not in props:
                continue
            st = state.get(x.property)
            value = st.current.stored.get("value") if st and st.current else None
            if not isinstance(value, (int, float)):
                continue
            if (x.min is not None and value < x.min) or (x.max is not None and value > x.max):
                bounds = f"{x.min:g}–{x.max:g}" if x.min is not None and x.max is not None \
                    else (f"at least {x.min:g}" if x.min is not None else f"at most {x.max:g}")
                out.append(Finding("gap", x.property, rule="expect.range",
                                   severity=x.severity,
                                   text=f"{x.property}: {render_value(st.current.stored)} is "
                                        f"outside {bounds}{why}"))
        elif x.rule == "status_dated":
            # D49d: a status known only by the date a source mentioned it says
            # when we heard, not when it happened
            if not status_prop or (props and status_prop not in props):
                continue
            st = state.get(status_prop)
            if st and st.current and not any(e.claim.get("valid_from") or e.claim.get("period")
                                             for e in st.current.evidence):
                out.append(Finding("gap", status_prop, rule="expect.status_dated",
                                   severity=x.severity,
                                   text=f"{status_prop}: {status_now} since an unknown date "
                                        f"\u2014 find when it happened"))
    return out


# ------------------------------------------------------------------- verify


#: Above this many properties resting on one weak source, say it once about the
#: entity instead of once per property (D32c).
THIN_SOURCING_SUMMARY_AT = 3


def verify(store: Store, spec: EntitySpec, entity_id: str,
           state: dict[str, PropertyState], props: set[str] | None = None,
           relations: dict[str, PropertyState] | None = None) -> list[Finding]:
    out: list[Finding] = []
    thin: list[tuple[str, PropertyState]] = []
    for name, st in list(state.items()) + list((relations or {}).items()):
        if props and name not in props:
            continue
        for value in st.unverified:
            out.append(Finding("verify", name, rule="verify.unverified_update", text=
                               f"{name}: unverified update → {render_value(value.stored)} "
                               f"({_conf(value)}: {', '.join(value.domains)})"))
        if st.current_is_unverified and st.current:
            thin.append((name, st))
        if st.current and not any(e.event.quote_verified for e in st.current.evidence):
            out.append(Finding("verify", name, rule="verify.unchecked_quote", text=
                               f"{name}: the quote behind {render_value(st.current.stored)} "
                               f"was never checked against its source"))
        if st.events and st.contested:
            for value in st.contested:
                out.append(Finding("verify", name, rule="verify.conflicting_record", text=
                                   f"{name}: conflicting record of one event — "
                                   f"{render_value(value.stored)}"))

    out += _thin_sourcing(thin)
    out += _derived_with_rejected_inputs(store, entity_id, props)
    out += shared_ids(store, spec, entity_id, props)
    out += status_timeline_findings(store, spec, entity_id, props)
    return out


def _thin_sourcing(thin: list[tuple[str, PropertyState]]) -> list[Finding]:
    """A value nothing supports well — said once per entity when it is the norm.

    After a bulk import every property of every entity rests on one aggregator,
    and listing them one by one buried the real disagreements under a wall of
    `country: US is the best available…`. One source being thin is a fact about
    the entity, not about each of its fields (D32c).
    """
    if not thin:
        return []
    if len(thin) < THIN_SOURCING_SUMMARY_AT:
        return [Finding("verify", name, rule="verify.thin_sourcing", severity=1, text=
                        f"{name}: {render_value(st.current.stored)} is the best "
                        f"available but nothing supports it well ({_conf(st.current)})")
                for name, st in thin]
    domains = sorted({d for _, st in thin for d in st.current.domains})
    names = ", ".join(name for name, _ in thin)
    return [Finding("verify", "*", rule="verify.thin_sourcing", severity=1, text=
                    f"{len(thin)} properties rest on {' and '.join(domains)} alone "
                    f"and nothing corroborates them: {names}")]


def _derived_with_rejected_inputs(store: Store, entity_id: str,
                                  props: set[str] | None) -> list[Finding]:
    out = []
    for claim in store.query("SELECT * FROM claims WHERE entity_id=? AND kind='derived' "
                             "AND status='merged' AND inputs IS NOT NULL", (entity_id,)):
        if props and claim.property not in props:
            continue
        for input_id in json.loads(claim.inputs):
            source = store.get("claims", input_id)
            if source is None or source.status == "rejected":
                out.append(Finding("verify", claim.property, rule="verify.derived_rejected",
                                   text=f"{claim.property}: derived from {input_id}, which was "
                                   f"rejected"))
            elif _withdrawn(store, source):
                out.append(Finding("verify", claim.property, rule="verify.derived_rejected",
                                   text=f"{claim.property}: derived from {source.property}="
                                   f"{render_value(json.loads(source.value))}, which has "
                                   f"since been retracted"))
    return out


def shared_ids(store: Store, spec: EntitySpec, entity_id: str,
               props: set[str] | None = None) -> list[Finding]:
    """An external id another entity also holds: the strongest duplicate signal
    (D21). Shown until the pair is merged or recorded as different."""
    from .identity import canonical, different, members
    from .relations import entity_label
    mine = members(store, entity_id)
    out = []
    for id_name in spec.identity.external_ids:
        if props and id_name not in props:
            continue
        marks = ",".join("?" for _ in mine)
        for row in store.query(
                f"SELECT DISTINCT json_extract(value,'$.value') AS v FROM claims "
                f"WHERE entity_id IN ({marks}) AND property=? AND status='merged' "
                f"AND retracted=0", (*mine, id_name)):
            others = {canonical(store, r.entity_id) for r in store.query(
                "SELECT entity_id FROM claims WHERE property=? AND status='merged' "
                "AND retracted=0 AND lower(json_extract(value,'$.value'))=lower(?)",
                (id_name, str(row.v)))}
            for other in sorted(others - set(mine)):
                if store.get("entities", other).type != spec.name or \
                        different(store, entity_id, other):
                    continue
                out.append(Finding("verify", id_name, rule="verify.shared_id", severity=3,
                                   text=f"{id_name} {row.v} is also held by "
                                   f"{entity_label(store, other)} ({other}) — a likely "
                                   f"duplicate: merge them or record not-same"))
    return out


def _withdrawn(store: Store, claim) -> bool:
    """Has a later retraction withdrawn this claim's value? A retraction is a new
    claim naming the value, so the input row itself never changes."""
    from .values import agrees
    stored = json.loads(claim.value)
    for r in store.query(
            "SELECT * FROM claims WHERE entity_id=? AND property=? AND retracted=1 "
            "AND status='merged'", (claim.entity_id, claim.property)):
        if agrees(stored, json.loads(r.value)) and effective_date(r) >= effective_date(claim):
            return True
    return False


def firm(store: Store, claim, cfg=None) -> bool:
    """Could this claim stand on its own — clear the supersede threshold alone?

    Timelines only take a step from firm evidence (D13e). A lone blog post that
    the engine refused to believe must not become history, and must not invent a
    "stepped back" finding either.
    """
    from .config import load_config
    from .scoring import load_evidence, weight
    cfg = cfg or load_config()
    threshold = cfg.get("scoring", "supersede_threshold", default=0.6)
    return weight(load_evidence(store, claim), cfg, None, clock_date()) >= threshold


def status_timeline(store: Store, spec: EntitySpec, entity_id: str,
                    cfg=None) -> list[tuple[str, str]]:
    """The status values in date order, repeats collapsed: [(date, value), ...].
    Only firm evidence takes a step."""
    prop = _status_property(spec)
    if not prop:
        return []
    rows = store.query(
        "SELECT * FROM claims WHERE entity_id=? AND property=? AND status='merged' "
        "AND retracted=0 AND kind IN ('stated','derived') ORDER BY created_at",
        (entity_id, prop))
    # a stage a source only recounts on its way to a later one is not a step (D52)
    from .claims import _recounted
    from .scoring import load_evidence
    recounted = {e.claim.id for e in _recounted([load_evidence(store, r) for r in rows],
                                                 prop, spec)}
    steps = sorted((effective_date(r)[:10], json.loads(r.value)["value"])
                   for r in rows if r.id not in recounted and firm(store, r, cfg))
    out: list[tuple[str, str]] = []
    for when, value in steps:
        if not out or out[-1][1] != value:
            out.append((when, value))
    return out


def status_milestones(store: Store, spec: EntitySpec, entity_id: str,
                      cfg=None) -> list[dict]:
    """Each stage the entity has reached or is expected to reach, in stage order
    (D49d): `{"status", "date", "expected"}`. A stage reached is dated by when it
    happened (`valid_from`), never by when a source mentioned it; one we only
    know was reached has no date. Only firm evidence marks a stage reached, as
    for the timeline (D13e); an expected stage is a projection not yet reached."""
    prop = _status_property(spec)
    if not prop or prop not in spec.properties:
        return []
    values = spec.properties[prop].values or []
    rows = store.query(
        "SELECT * FROM claims WHERE entity_id=? AND property=? AND status='merged' "
        "AND retracted=0 AND kind IN ('stated','derived','projection')", (entity_id, prop))
    reached: dict[str, str | None] = {}
    expected: dict[str, str] = {}
    for r in rows:
        value = json.loads(r.value)["value"]
        when = (r.get("valid_from") or r.get("period") or "")[:10] or None
        if r.kind == "projection":
            if when:
                expected[value] = min(expected.get(value, when), when)
        elif firm(store, r, cfg):
            if value not in reached:
                reached[value] = when
            elif when and (reached[value] is None or when < reached[value]):
                reached[value] = when
    # a stage past the one the entity is in now was a step the evidence later
    # took back; the timeline and `verify.status_backward` say so, not this line
    current = _current_status(store, spec, entity_id, prop, cfg)
    order = {v: i for i, v in enumerate(values)}
    out = []
    for v in values:
        if v in reached and (current is None or order[v] <= order.get(current, len(values))):
            out.append({"status": v, "date": reached[v], "expected": False})
        elif v in expected and v not in reached:
            out.append({"status": v, "date": expected[v], "expected": True})
    return out


def _current_status(store: Store, spec: EntitySpec, entity_id: str, prop: str,
                    cfg=None) -> str | None:
    steps = status_timeline(store, spec, entity_id, cfg)
    return steps[-1][1] if steps else None


def render_milestones(milestones: list[dict]) -> str:
    return " \u00b7 ".join(
        f"{m['status']} " + ("expected " if m["expected"] else "") + (m["date"] or "\u2014")
        for m in milestones)


def status_timeline_findings(store: Store, spec: EntitySpec, entity_id: str,
                             props: set[str] | None = None) -> list[Finding]:
    machine = spec.status_machine
    if machine is None or (props and machine.property not in props):
        return []
    values = spec.properties[machine.property].values or []
    order = machine.order(values)
    terminal = machine.terminal
    out = []
    steps = status_timeline(store, spec, entity_id)
    for (_, before), (when, after) in zip(steps, steps[1:]):
        if before in terminal:
            out.append(Finding("verify", machine.property, rule="verify.status_backward",
                               severity=3, text=f"{machine.property}: moved out of terminal status "
                               f"{before!r} to {after!r} on {when}"))
        elif order.get(after, 0) < order.get(before, 0):
            out.append(Finding("verify", machine.property, rule="verify.status_backward",
                               severity=3, text=f"{machine.property}: stepped back from {before!r} to "
                               f"{after!r} on {when}"))
    return out


# ------------------------------------------------------------------ helpers


def contested(state: dict[str, PropertyState],
              props: set[str] | None = None) -> list[Finding]:
    out = []
    for name, st in state.items():
        if props and name not in props:
            continue
        if st.contested and st.current and not st.events:
            rivals = "; ".join(f"{render_value(v.stored)} ({_conf(v)})" for v in st.contested)
            out.append(Finding("contested", name, rule="contested", text=
                               f"{name}: {render_value(st.current.stored)} "
                               f"({_conf(st.current)}) vs {rivals}"))
    return out


def rumours(state: dict[str, PropertyState], props: set[str] | None = None) -> list[Finding]:
    return [Finding("rumour", name, f"{name}: {render_value(v.stored)} ({_conf(v)})",
                    rule="rumour", severity=1)
            for name, st in state.items() if not props or name in props
            for v in st.rumours]


def _status_property(spec: EntitySpec) -> str | None:
    if spec.status_machine:
        return spec.status_machine.property
    return "status" if "status" in spec.properties else None


def _current(st: PropertyState | None):
    return st.current.stored.get("value") if st and st.current else None


def _date_value(stored: dict) -> date | None:
    value = stored.get("value")
    if not isinstance(value, str):
        return None
    try:
        parsed, precision = parse_date(value)
        return date_bounds(parsed, precision)[1]   # a period passes when it ENDS
    except ValueError:
        return None
