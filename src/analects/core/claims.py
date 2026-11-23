"""What the graph currently says about an entity.

Claims are never edited, so "current" is computed: group the claims that assert
the same value, score each group (scoring.py), apply retractions, then decide
which group is current under the supersede rule.

The output distinguishes five states, because an analyst needs to tell them
apart and a brief is built from them (slice 3):

    current      believed now
    unverified   newer, but not yet supported enough to replace current (D6a)
    contested    another value, overlapping in time, above the floor
    rumours      anonymous sourcing; never current while anything else exists
    projections  about the future; never contests a stated value
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from ..packs.loader import EntitySpec, PropertySpec, Schema
from .config import Config
from .scoring import (Evidence, ScoredValue, as_of_filter, combine, effective_date,
                      known_at_filter, load_evidence, overlaps, qualifies, weight)
from .store import Row, Store, clock_date
from .values import agrees, start_bound


@dataclass
class PropertyState:
    name: str
    spec: PropertySpec
    current: ScoredValue | None = None
    current_is_unverified: bool = False
    values: list[ScoredValue] = field(default_factory=list)      # multi properties
    unverified: list[ScoredValue] = field(default_factory=list)
    contested: list[ScoredValue] = field(default_factory=list)
    rumours: list[ScoredValue] = field(default_factory=list)
    projections: list[ScoredValue] = field(default_factory=list)
    retracted: list[ScoredValue] = field(default_factory=list)
    periods: dict[str, ScoredValue] = field(default_factory=dict)
    events: list[ScoredValue] = field(default_factory=list)      # temporal: event

    @property
    def is_contested(self) -> bool:
        """An unverified update is a disagreement too — it is simply a NEW one.

        The two lists are kept disjoint so nothing is rendered twice, but a
        property with either is contested.
        """
        return bool(self.contested or self.unverified)

    @property
    def needs_verifying(self) -> bool:
        return bool(self.unverified) or self.current_is_unverified


def entity_state(store: Store, spec: EntitySpec, entity_id: str, cfg: Config, *,
                 include_staged: bool = False, as_of: str | None = None,
                 known_at: str | None = None, on: date | None = None,
                 ) -> dict[str, PropertyState]:
    from .identity import members
    ids = members(store, entity_id)       # a merged entity reads as one (D20b)
    statuses = ("merged", "staged") if include_staged else ("merged",)
    marks = ",".join("?" for _ in statuses)
    id_marks = ",".join("?" for _ in ids)
    rows = store.query(
        f"SELECT * FROM claims WHERE entity_id IN ({id_marks}) AND status IN ({marks}) "
        f"ORDER BY created_at", (*ids, *statuses))

    def timeless(row: Row) -> bool:
        """A static fact (a name, a member id) has no time dimension (D18c)."""
        prop = spec.prop(row.property)
        return prop is not None and prop.temporal == "static"

    rows = [r for r in rows
            if (timeless(r) or as_of_filter(r, as_of)) and known_at_filter(r, known_at)]
    if len(ids) > 1:
        rows = [_as_alias(r, spec, ids[0]) for r in rows]
    by_prop: dict[str, list[Row]] = {}
    for row in rows:
        by_prop.setdefault(row.property, []).append(row)

    out: dict[str, PropertyState] = {}
    for prop_name, claims in by_prop.items():
        prop_spec = spec.prop(prop_name)
        if prop_spec is None:                      # property retired from the pack
            continue
        out[prop_name] = property_state(store, prop_name, prop_spec, claims, cfg, on,
                                        entity_spec=spec, as_of=as_of)
    return out


def _as_alias(row: Row, spec: EntitySpec, kept: str) -> Row:
    """D20c: after a merge, a merged-away entity's name is an alias of the kept one,
    not a rival for its name. Its single-valued name claims are read as members of
    the pack's first multi-valued name field (e.g. `aliases`)."""
    if row.entity_id == kept or row.property not in spec.identity.name_fields:
        return row
    prop = spec.prop(row.property)
    if prop is None or prop.multi:
        return row
    alias_field = next((f for f in spec.identity.name_fields
                        if spec.prop(f) and spec.prop(f).multi), None)
    if alias_field is None:
        return row
    return Row("claims", {**row.data, "property": alias_field})


def property_state(store: Store, name: str, spec: PropertySpec, claims: list[Row],
                   cfg: Config, on: date | None = None,
                   entity_spec: EntitySpec | None = None,
                   as_of: str | None = None) -> PropertyState:
    state = PropertyState(name, spec)
    tolerance = cfg.get("scoring", "approx_tolerance", default=0.05)
    floor = cfg.get("scoring", "contested_floor", default=0.3)
    today = on or clock_date()

    evidence = [load_evidence(store, c) for c in claims]
    retractions = [e for e in evidence if e.claim.retracted]
    recounted = _recounted(evidence, name, entity_spec)
    assertions = [e for e in evidence if not e.claim.retracted and e not in recounted]

    input_scores = _input_scores(store, assertions, cfg, entity_spec, today)

    if spec.temporal == "event":
        # Two events with the same value on different dates are two events.
        groups = _group(assertions, tolerance,
                        key=lambda e: (e.claim.kind == "projection", effective_date(e.claim)))
    else:
        groups = _group(assertions, tolerance, key=lambda e: e.claim.kind == "projection")
    for group in groups:
        group.score, group.independent_sources = combine(
            group.evidence, cfg, spec, today, input_scores)
        firm = [e for e in group.evidence if e.claim.kind != "rumoured"]
        if firm:
            group.firm_score, group.firm_sources = combine(
                firm, cfg, spec, today, input_scores)

    # An ending names a value that held before it. With nothing else to say when
    # it began, it is history only: never current, never contesting (D52).
    groups = [g for g in groups
              if not all(e.claim.get("ended") for e in g.evidence) or _ending_alone(g, as_of)]
    live, retracted = [], []
    for group in groups:
        if _is_retracted(group, retractions, tolerance):
            retracted.append(group)
        else:
            live.append(group)
    state.retracted = retracted

    state.projections = [g for g in live if "projection" in g.kinds]
    factual = [g for g in live if "projection" not in g.kinds]
    state.rumours = [g for g in factual if g.is_rumour_only]

    if spec.temporal == "event":
        # Something that happened on a date is never current and never expires;
        # it is simply part of the record, newest first (D18e).
        state.events = sorted([g for g in factual if not g.is_rumour_only],
                              key=lambda g: g.newest, reverse=True)
        # Two accounts of the SAME event (same target, same date) that disagree —
        # a member recorded as voting aye and no in one division — conflict.
        by_occasion: dict[tuple, list[ScoredValue]] = {}
        for g in state.events:
            by_occasion.setdefault((str(g.stored.get("value")), g.newest), []).append(g)
        for accounts in by_occasion.values():
            if len(accounts) > 1:
                accounts.sort(key=lambda g: -g.score)
                state.contested.extend(accounts[1:])
        return state

    if spec.temporal == "period":
        for group in factual:
            period = group.evidence[0].claim.get("period") or "—"
            best = state.periods.get(period)
            if best is None or group.score > best.score:
                state.periods[period] = group
        return state

    # "Has this value expired?" is asked as at the date being read: with --as-of
    # 2025, a range that ended in 2025 is still live.
    as_at = _as_date(as_of) or today

    if spec.multi:
        # A set drops members whose validity has ended — a party left in 2023
        # or a ministerial post held until 2022 is history, not current (D8b).
        state.values = sorted([g for g in factual
                               if g.score >= floor and not g.expired(as_at)
                               and not g.not_yet(as_at)],
                              key=lambda g: -g.score)
        return state

    _choose_current(state, factual, cfg, floor, as_at)
    return state


def _recounted(evidence: list[Evidence], name: str,
               entity_spec: EntitySpec | None) -> list[Evidence]:
    """Undated stages a source mentions on its way to a later, dated one (D52).

    "Project Example, announced last July, began construction this year": stored as
    `announced` with no date and `construction` from 2026, both from one article.
    Read as a claim that it is announced NOW, the article corroborates the stage it
    reports as over, and the status reads as disputed. Where the pack's status
    machine says the undated stage leads to the dated one, the source is telling
    the sequence: the undated claim stays on the record and in the timeline, and
    is left out of what is current. The other way round — a dated early stage and
    an undated later one ("began in 2025, now operational") — is the present
    tense, and counts.
    """
    sm = entity_spec.status_machine if entity_spec else None
    if sm is None or sm.property != name:
        return []

    def value(ev: Evidence):
        return json.loads(ev.claim.value).get("value")

    def leads_to(a, b) -> bool:
        seen, todo = set(), [a]
        while todo:
            for nxt in sm.transitions.get(todo.pop(), []):
                if nxt == b:
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        return False

    dated = [e for e in evidence if e.claim.get("valid_from") and not e.claim.retracted]
    out = []
    for ev in evidence:
        c = ev.claim
        if c.retracted or c.get("ended") or c.get("valid_from") or c.get("valid_to") \
                or c.get("period"):
            continue
        if any(d.source.id == ev.source.id and value(d) != value(ev)
               and leads_to(value(ev), value(d)) for d in dated):
            out.append(ev)
    return out


def _ending_alone(group: ScoredValue, as_of: str | None) -> bool:
    """Keep a group of endings only when read at a date the source had already
    published: then it says the value held until the ending."""
    if not as_of:
        return True
    return any(start_bound(e.claim.recorded_at) <= start_bound(as_of) for e in group.evidence)


def _as_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def _choose_current(state: PropertyState, factual: list[ScoredValue], cfg: Config,
                    floor: float, as_at: date) -> None:
    """Recency proposes; confidence disposes (D6a).

    "Recent" means most recently LEARNED (record time), with valid time as the
    tie-break — and a value whose validity has run out, or has not begun, is not
    in the running (D32).
    """
    live = [g for g in factual
            if not g.expired(as_at) and not g.not_yet(as_at)]
    candidates = sorted(live, key=lambda g: (g.newest_recorded, g.newest_dated),
                        reverse=True)
    if not candidates:
        return

    qualified = [g for g in candidates if qualifies(g, cfg)]
    if qualified:
        state.current = qualified[0]
        # anything newer that could not qualify is an unverified update
        state.unverified = [
            g for g in candidates
            if g.newest_recorded > state.current.newest_recorded
            and g not in qualified and not g.is_rumour_only]
    else:
        # Nothing clears the bar. Show the least-bad value, flagged, and keep every
        # other candidate visible: a value must never silently disappear from the
        # view just because the whole property is weakly sourced.
        non_rumour = [g for g in candidates if not g.is_rumour_only]
        if non_rumour:
            state.current = max(non_rumour, key=lambda g: g.score)
            state.current_is_unverified = True
            state.unverified = [g for g in non_rumour if g is not state.current]

    if state.current is not None:
        current_claims = [e.claim for e in state.current.evidence]
        state.contested = [
            g for g in factual
            if g is not state.current and g.score >= floor and not g.is_rumour_only
            and g not in state.unverified
            and not _superseded(g, state.current)
            and any(overlaps(a, b) for a in current_claims
                    for b in [e.claim for e in g.evidence])]


def _superseded(older: ScoredValue, current: ScoredValue) -> bool:
    """Is `older` simply the value before a transition to `current`? (D13d)

    When the believed value states a start date, an earlier open-ended value is
    implicitly closed by it: commons until 10 January 2025, lords from then. That
    is history, not a dispute. If the older value starts on or after the current
    one's start (an undated filing from 10 January against an 8-K effective 1
    January), the two genuinely disagree about the same period and stay
    contested.
    """
    starts = [start_bound(e.claim.get("valid_from")) for e in current.evidence
              if e.claim.get("valid_from")]
    if not starts:
        return False
    current_start = min(starts)
    for ev in older.evidence:
        if ev.claim.get("valid_to"):
            continue                      # an explicit end is handled by overlaps()
        if start_bound(effective_date(ev.claim)) >= current_start:
            return False
    return True


def _group(evidence: list[Evidence], tolerance: float, key) -> list[ScoredValue]:
    """Cluster evidence asserting the same value AT THE SAME TIME.

    Matching text is not enough: "Labour, 2019-2023" and "Labour, from 2026" are
    two facts about two periods, not one fact with two sources (D6g). Found with
    the politician pack, where a membership that ended and a rumour of rejoining
    were being counted as corroboration of each other. Projections never mix
    with facts.
    """
    groups: list[ScoredValue] = []
    for ev in evidence:
        stored = json.loads(ev.claim.value)
        for group in groups:
            if key(ev) != key(group.evidence[0]):
                continue
            if not agrees(group.stored, stored, tolerance):
                continue
            if not any(overlaps(ev.claim, other.claim) for other in group.evidence):
                continue
            group.evidence.append(ev)
            break
        else:
            groups.append(ScoredValue(stored=stored, evidence=[ev]))
    return groups


def _is_retracted(group: ScoredValue, retractions: list[Evidence],
                  tolerance: float) -> bool:
    """A retraction removes the value it names, from its date onwards (D8)."""
    for ev in retractions:
        stored = json.loads(ev.claim.value)
        if agrees(group.stored, stored, tolerance):
            if start_bound(effective_date(ev.claim)) >= group.newest_start:
                return True
    return False


def _input_scores(store: Store, evidence: list[Evidence], cfg: Config,
                  entity_spec: EntitySpec | None, today: date
                  ) -> dict[str, tuple[list[float], bool]]:
    """A derived claim is worth its source weight times its weakest input (D7).

    Each input is weighed under ITS OWN property, so an input that has gone stale
    drags the derived value down with it. The flag says whether every input came
    from the derivation's own event — in which case the source weight is already
    counted in those scores and must not be applied twice (D7d).
    """
    out: dict[str, tuple[list[float], bool]] = {}
    for ev in evidence:
        if ev.claim.kind != "derived":
            continue
        raw = ev.claim.get("inputs")
        ids = json.loads(raw) if raw else []
        scores: list[float] = []
        sources: list[bool] = []
        for claim_id in ids:
            claim = store.get("claims", claim_id)
            if claim is None or claim.status == "rejected":
                scores.append(0.0)          # a rejected input is worth nothing
                continue
            input_spec = entity_spec.prop(claim.property) if entity_spec else None
            scores.append(weight(load_evidence(store, claim), cfg, input_spec, today))
            sources.append(claim.event_id == ev.claim.event_id)
        out[ev.claim.id] = (scores, bool(sources) and all(sources))
    return out


def relation_state(store: Store, schema: "Schema", entity_id: str, entity_type: str,
                   cfg: Config, *, include_staged: bool = False,
                   as_of: str | None = None, known_at: str | None = None,
                   on: date | None = None) -> tuple[dict, dict]:
    """Relations as claims: the same grouping, scoring and retraction (D9b).

    Outgoing edges keep the pack's own cardinality. Incoming ones are always a
    set — an operator has many sites even where a site has one operator.
    """
    from .relations import edge_claims, edge_property_spec, display_name

    outgoing_rows, incoming_rows = edge_claims(
        store, schema, entity_id, entity_type, include_staged=include_staged)

    def keep(rows, static=False):
        return [r for r in rows
                if (static or as_of_filter(r, as_of)) and known_at_filter(r, known_at)]

    outgoing: dict[str, PropertyState] = {}
    for edge_name, rows in outgoing_rows.items():
        ref = schema.edge(entity_type, edge_name)
        rows = [_relabel(store, row, schema)
                for row in keep(rows, static=ref.spec.temporal == "static")]
        if not rows:
            continue
        outgoing[edge_name] = property_state(
            store, edge_name, edge_property_spec(ref), rows, cfg, on, as_of=as_of)

    incoming: dict[str, PropertyState] = {}
    for key, rows in incoming_rows.items():
        subject_type, edge_name = key.split(".", 1)
        ref = schema.edge(subject_type, edge_name)
        rows = keep(rows, static=ref.spec.temporal == "static")
        if not rows:
            continue
        spec = edge_property_spec(ref)
        spec.multi = True
        label = display_name(schema, entity_type, subject_type, edge_name)
        # Read from the other end: the value of an incoming claim is US, so flip
        # it to the subject before grouping — otherwise every site operated by
        # one company would collapse into a single value.
        flipped = [_point_at_subject(store, row, schema) for row in rows]
        incoming[label] = property_state(store, label, spec, flipped, cfg, on,
                                         as_of=as_of)
    return outgoing, incoming


def _relabel(store: Store, row: Row, schema: "Schema") -> Row:
    """Labels are looked up when read, not frozen when written (D12c); a target
    that was merged away is shown as the entity it was merged into (D20b)."""
    from .identity import canonical
    from .relations import entity_label

    stored = json.loads(row.value)
    stored["value"] = canonical(store, stored["value"])
    stored["label"] = entity_label(store, stored["value"], schema)
    return Row("claims", {**row.data, "value": json.dumps(stored, sort_keys=True)})


def _point_at_subject(store: Store, row: Row, schema: "Schema" = None) -> Row:
    from .relations import entity_label

    from .identity import canonical

    stored = json.loads(row.value)
    subject_id = canonical(store, row.entity_id)
    subject = store.get("entities", subject_id)
    value = {
        "value": subject_id,
        "ref": True,
        "raw": subject_id,
        "label": entity_label(store, subject_id, schema),
        "type": subject.type if subject else None,
    }
    if stored.get("attributes"):
        value["attributes"] = stored["attributes"]
    return Row("claims", {**row.data, "value": json.dumps(value, sort_keys=True)})


def history(store: Store, entity_id: str, prop: str, cfg: Config,
            on: date | None = None, spec: PropertySpec | None = None,
            schema: Schema | None = None) -> list[dict]:
    """Every claim for a property, newest first, with its evidence and weight.

    The weight shown is the faded one: pass the property spec (or a schema to
    look it up from) or an old claim will look as strong as the day it landed.
    """
    if spec is None and schema is not None:
        entity = store.get("entities", entity_id)
        if entity is not None:
            spec = schema.entity(entity.type).prop(prop)
    from .identity import members
    ids = members(store, entity_id)
    marks = ",".join("?" for _ in ids)
    rows = store.query(
        f"SELECT * FROM claims WHERE entity_id IN ({marks}) AND property=? "
        f"AND status!='rejected' ORDER BY created_at", (*ids, prop))
    today = on or clock_date()
    out = []
    for row in rows:
        ev = load_evidence(store, row)
        out.append({
            "claim_id": row.id,
            "value": json.loads(row.value),
            "kind": row.kind,
            "retraction": bool(row.retracted),
            "ended": row.get("ended"),
            "valid_from": row.get("valid_from"),
            "valid_to": row.get("valid_to"),
            "period": row.get("period"),
            "recorded_at": row.recorded_at,
            "effective": effective_date(row),
            "status": row.status,
            "weight": round(weight(ev, cfg, spec, today), 3),
            "quote_verified": bool(ev.event.quote_verified),
            "source": ev.source.domain,
            "source_type": ev.source.source_type,
            "locator": ev.event.locator,
            "quote": ev.event.quote,
            "method": row.get("method"),
        })
    out.sort(key=lambda r: (r["effective"], r["recorded_at"]), reverse=True)
    return out
