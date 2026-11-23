"""Staged writes: entities, claims, merge and reject.

Everything is staged first (hard rule 3). Ids are permanent from the moment of
staging, so a staged claim can cite a staged event (D4).

Merge pulls dependencies with it (a claim's event); reject pushes cascades the
other way (an event's claims). Rejected rows are kept, never deleted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..env import env
from ..ids import new_id
from ..packs.loader import CLAIM_KINDS, EntitySpec, Schema
from .store import STAGED_TABLES, Row, Store, utcnow
from .values import end_bound, parse_date, parse_value, start_bound


class WriteError(Exception):
    """Raised with a message aimed at the agent, naming the rule and the way out."""


class AmbiguousEntity(WriteError):
    """Hard rule 5: the resolver found something this might already be.

    Its own type because the answer depends on who is asking. A person is told
    to look and decide; an importer is not allowed to decide, so it defers the
    record instead of guessing either way (D22, D31g).
    """

    def __init__(self, message: str, candidates: list | None = None):
        super().__init__(message)
        self.candidates = candidates or []


@dataclass
class WriteResult:
    id: str
    kind: str
    reused: bool = False
    warnings: list[str] = field(default_factory=list)


# ----------------------------------------------------------------- entities


def add_entity(store: Store, schema: Schema, *, type_name: str,
               fields: dict[str, str], from_event: str,
               edges: dict[str, str] | None = None,
               rejected_candidates: str | None = None,
               changeset_id: str | None = None) -> WriteResult:
    spec = schema.entity(type_name)
    event = _require_event(store, from_event)
    warnings: list[str] = []

    unknown = set(fields) - set(spec.properties)
    if unknown:
        raise WriteError(
            f"{type_name} has no propert{'y' if len(unknown) == 1 else 'ies'} "
            f"{', '.join(sorted(unknown))}. Known: {', '.join(sorted(spec.properties))}")

    edges = edges or {}
    unknown_edges = set(edges) - set(spec.edges)
    if unknown_edges:
        raise WriteError(
            f"{type_name} has no edge{'s' if len(unknown_edges) > 1 else ''} "
            f"{', '.join(sorted(unknown_edges))}. "
            f"Known: {', '.join(sorted(spec.edges)) or 'none'}")

    ruled_out = _check_candidates(store, schema, type_name, fields, edges,
                                  rejected_candidates)

    # `create_requires` and `required` are NOT checked here. At the moment of
    # creation an entity is always incomplete: its id, status and operator arrive
    # in the next few writes of the same session. The question is asked at review,
    # over the whole changeset, which is the first point it can be answered (D33b).
    cs_id = changeset_id or store.open_changeset()

    entity_id = store.insert("entities", {
        "id": new_id("entity"),
        "type": type_name,
        "pack": spec.pack,
        "pack_version": spec.pack_version,
        "created_from": event.id,
        "changeset_id": cs_id,
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })

    for prop, raw in fields.items():
        add_claim(store, schema, entity_id=entity_id, prop=prop, raw=raw,
                  from_event=event.id, changeset_id=cs_id)

    from .relations import add_relation
    for edge, target in edges.items():
        target_id = resolve_ref(store, schema, target)
        result = add_relation(store, schema, subject=entity_id, edge=edge,
                              object_=target_id, from_event=event.id,
                              changeset_id=cs_id)
        warnings += result.warnings

    # A candidate named as rejected is a decision someone made after looking: keep
    # it, or `analects dupes` asks the same question again straight away (D53). Not for a
    # shared external id: two records holding one id is a duplicate in the
    # sources themselves, and `analects dupes` should go on showing it.
    from .identity import different, not_same
    name = next((fields[f] for f in spec.identity.name_fields if fields.get(f)), entity_id)
    for candidate in ruled_out:
        if candidate.layer != "external_id" and \
                not different(store, entity_id, candidate.entity_id):
            not_same(store, a=entity_id, b=candidate.entity_id, changeset_id=cs_id,
                     why=f"named in --rejected-candidates when {name!r} was created: "
                         f"not {candidate.name!r}")

    return WriteResult(entity_id, "entity", warnings=warnings)


def _check_candidates(store: Store, schema: Schema, type_name: str,
                      fields: dict[str, str], edges: dict[str, str],
                      rejected_candidates: str | None) -> list:
    """Hard rule 5, as built (D13g): creating an entity runs the resolver.

    If it finds a match or a proposal, that candidate must be named in
    --rejected-candidates — the agent has looked at it and says this is a
    different entity — or the creation is refused. Near misses need not be named.
    Running the check here, rather than requiring a prior `analects find`, means it
    cannot be skipped. Returns the strong candidates that were named, so the
    creation can record each as a not-same decision (D53).
    """
    from .relations import entity_label
    from .resolve import find

    spec = schema.entity(type_name)
    name = next((fields[f] for f in spec.identity.name_fields if fields.get(f)), "")
    query = dict(fields)
    for edge, target in edges.items():
        try:
            target_id = resolve_ref(store, schema, target)
            query[edge] = entity_label(store, target_id, schema)
        except WriteError:
            query[edge] = target
    result = find(store, schema, name, type_name, fields=query)
    strong = result.strong
    if not strong:
        return []

    rejected: set[str] = set()
    for ref in (rejected_candidates or "").split(","):
        ref = ref.strip()
        if not ref or ref == "none":
            continue
        rejected.add(ref if store.get("entities", ref) else resolve_ref(store, schema, ref))
    missing = [c for c in strong if c.entity_id not in rejected]
    if missing:
        listed = "; ".join(f"{c.entity_id} {c.name!r} ({c.status}, {c.layer}: "
                           f"{', '.join(c.reasons)})" for c in missing)
        raise AmbiguousEntity(
            f"hard rule 5: the resolver found {len(missing)} existing "
            f"{type_name}{'s' if len(missing) > 1 else ''} this may be — {listed}. "
            f"Use the existing entity, or if this really is a different one, name "
            f"{'them' if len(missing) > 1 else 'it'} in --rejected-candidates.",
            missing)
    return strong


def _creation_warnings(spec: EntitySpec, fields: dict[str, str],
                       edges: dict[str, str] | None = None) -> list[str]:
    """Pack hints WARN, they never refuse (D13b)."""
    warnings = []
    missing_required = [
        name for name, p in spec.properties.items() if p.required and name not in fields
    ]
    # and what is expected of an entity like this one, judged on the fields it is
    # created with: a peer's surname, not a councillor's (D66)
    from .brief import parse_where
    from .scopes import _clause_holds
    for x in spec.expectations:
        if x.rule != "required_when" or not x.property or x.status or x.property in fields \
                or x.property in missing_required or x.property not in spec.properties:
            continue
        if x.where:
            field, _, _ = clause = parse_where(x.where)
            if field not in fields or not _clause_holds(clause, fields[field]):
                continue
        missing_required.append(x.property)
    if missing_required:
        warnings.append(
            f"required propert{'y' if len(missing_required) == 1 else 'ies'} not given: "
            f"{', '.join(missing_required)}")

    rule = spec.identity.create_requires
    if rule:
        satisfied = False
        for group in rule.get("any_of", []):
            if _group_satisfied(spec, group, fields, edges or {}):
                satisfied = True
                break
        if not satisfied:
            warnings.append(
                f"thin creation: {spec.name} wants "
                f"{_describe_create_requires(rule)}. If the mention is vague, "
                f"`analects defer --reason ambiguous_entity` instead.")
    return warnings


def _group_satisfied(spec: EntitySpec, group: list[Any], fields: dict[str, str],
                     edges: dict[str, str]) -> bool:
    for term in group:
        if term == "external_id":
            if not any(x in fields for x in spec.identity.external_ids):
                return False
        elif term in ("name_fields",):
            if not any(f in fields for f in spec.identity.name_fields):
                return False
        elif isinstance(term, dict):
            kind, value = next(iter(term.items()))
            if kind == "prop" and value not in fields:
                return False
            if kind == "edge" and value not in edges:
                return False
        else:
            return False
    return True


def _describe_create_requires(rule: dict) -> str:
    parts = []
    for group in rule.get("any_of", []):
        terms = []
        for term in group:
            if isinstance(term, dict):
                terms.append(f"{next(iter(term.values()))}")
            else:
                terms.append(str(term).replace("_", " "))
        parts.append(" + ".join(terms))
    return " or ".join(parts)


# -------------------------------------------------------------------- claims


def add_claim(store: Store, schema: Schema, *, entity_id: str, prop: str, raw: str,
              from_event: str, kind: str = "stated", method: str | None = None,
              inputs: list[str] | None = None, low: str | None = None,
              high: str | None = None, retract: bool = False,
              valid_from: str | None = None, valid_to: str | None = None,
              period: str | None = None, on: str | None = None,
              ended_on: str | None = None, ended_by: str | None = None,
              changeset_id: str | None = None,
              ) -> WriteResult:
    entity = _require_entity(store, entity_id)
    spec = schema.entity(entity.type)
    event = _require_event(store, from_event)
    warnings: list[str] = []

    prop_spec = spec.prop(prop)
    if prop_spec is None:
        if prop in spec.edges:
            raise WriteError(
                f"{prop!r} is an edge, not a property. Relations are written with "
                f"`analects add relation` (slice 2).")
        raise WriteError(
            f"{entity.type} has no property {prop!r}. "
            f"Known: {', '.join(sorted(spec.properties))}")

    if kind not in CLAIM_KINDS:
        raise WriteError(f"unknown claim kind {kind!r}. "
                         f"Use one of: {', '.join(sorted(CLAIM_KINDS))}")
    if kind == "derived" and not method:
        raise WriteError("a derived claim must show its working: pass --method")
    if kind != "derived" and method:
        raise WriteError("--method only applies to --kind derived")
    if inputs and kind != "derived":
        raise WriteError("--inputs only applies to --kind derived")
    if kind == "derived" and not inputs:
        warnings.append(
            "derived claim with no --inputs: it cannot be scored from its inputs, "
            "and nothing will flag it if one of them is retracted")
    for claim_id in inputs or []:
        if store.get("claims", claim_id) is None:
            raise WriteError(f"input claim {claim_id} does not exist")

    stored = parse_value(prop_spec, prop, raw, low=low, high=high)

    if retract and kind != "stated":
        raise WriteError("a retraction states that a value was withdrawn; "
                         "it takes no --kind")

    valid_to, ended = check_ending(prop, prop_spec.temporal, ended_on=ended_on,
                                   ended_by=ended_by, valid_to=valid_to,
                                   retract=retract, kind=kind)
    valid_from, valid_to, event_warnings = check_time(
        prop, prop_spec.temporal, valid_from=valid_from, valid_to=valid_to, on=on)
    warnings += event_warnings
    if period and prop_spec.temporal != "period":
        raise WriteError(f"{prop} is not a period property; use --valid-from instead")
    if prop_spec.temporal == "period" and not period:
        warnings.append(f"{prop} is a period property; without --period it cannot be "
                        f"compared with other periods")
    check_range(valid_from, valid_to)

    source = store.get("sources", event.source_id)
    recorded_at = source.get("published_at") or event.get("observed_at") or utcnow()[:10]

    existing = _same_claim(store, entity_id, prop, _json(stored), kind, event.id,
                           valid_from, valid_to, period, retract, method, ended)
    if existing:
        # The same value, for the same time, from the same event: there is
        # nothing new to say (D31d). This is what makes re-running an import a
        # no-op rather than a second copy of everything it already wrote.
        return WriteResult(existing.id, "claim", reused=True, warnings=warnings)

    cs_id = changeset_id or store.open_changeset()
    claim_id = store.insert("claims", {
        "id": new_id("claim"),
        "entity_id": entity_id,
        "property": prop,
        "value": _json(stored),
        "kind": kind,
        "retracted": int(retract),
        "event_id": event.id,
        "method": method,
        "inputs": _json(inputs) if inputs else None,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "ended": ended,
        "period": period,
        "recorded_at": recorded_at,
        "pack_version": spec.pack_version,
        "changeset_id": cs_id,
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(claim_id, "claim", warnings=warnings)


def _same_claim(store: Store, entity_id: str, prop: str, value: str, kind: str,
                event_id: str, valid_from: str | None, valid_to: str | None,
                period: str | None, retract: bool, method: str | None,
                ended: str | None = None) -> Row | None:
    """An identical, still-live claim on the same entity from the same event."""
    rows = store.query(
        "SELECT * FROM claims WHERE entity_id=? AND property=? AND event_id=? "
        "AND value=? AND kind=? AND retracted=? AND status!='rejected' "
        "AND valid_from IS ? AND valid_to IS ? AND period IS ? AND method IS ? "
        "AND ended IS ? LIMIT 1",
        (entity_id, prop, event_id, value, kind, int(retract),
         valid_from, valid_to, period, method, ended))
    return rows[0] if rows else None


def check_ending(name: str, temporal: str, *, ended_on: str | None,
                 ended_by: str | None, valid_to: str | None, retract: bool,
                 kind: str) -> tuple[str | None, str | None]:
    """`--ended-on D` / `--ended-by D`: the value stopped being true (D52).

    Not a retraction, which says the source withdrew the value. An ending says
    the value held and then stopped: on D, or at some point up to D when the
    source gives only an upper bound ("left the project months before June").
    Returns (valid_to, ended).
    """
    if not (ended_on or ended_by):
        return valid_to, None
    if ended_on and ended_by:
        raise WriteError("pass --ended-on or --ended-by, not both")
    if valid_to:
        raise WriteError("an ending carries its own date; drop --valid-to")
    if retract:
        raise WriteError("--retract says the source withdrew a value; an ending says "
                         "it stopped being true. Pass one or the other")
    if kind != "stated":
        raise WriteError("an ending is stated by a source; it takes no --kind")
    if temporal not in ("valid_range", "period"):
        raise WriteError(f"{name} is {temporal}: only a value that holds for a time "
                         f"can end")
    when = ended_on or ended_by
    try:
        parse_date(when)
    except ValueError as exc:
        raise WriteError(str(exc)) from None
    return when, ("on" if ended_on else "by")


def check_range(valid_from: str | None, valid_to: str | None) -> None:
    """A range must not end before it starts, comparing what each date covers."""
    if valid_from and valid_to and end_bound(valid_to) < start_bound(valid_from):
        raise WriteError("the value ends before it starts: check --valid-from and "
                         "the end date")


def check_time(name: str, temporal: str, *, valid_from: str | None,
               valid_to: str | None, on: str | None) -> tuple[str | None, str | None,
                                                           list[str]]:
    """Validate time arguments against a property's or edge's temporal kind.

    An event takes `--on DATE` (stored as valid_from, with no end); state takes a
    valid range; a static fact takes neither.
    """
    warnings: list[str] = []
    if temporal == "static":
        if valid_from or valid_to or on:
            raise WriteError(f"{name} is static (timeless); it takes no dates")
    elif temporal == "event":
        if valid_from or valid_to:
            raise WriteError(f"{name} is an event: it happened ON a date. "
                             f"Use --on DATE, not a valid range")
        if not on:
            warnings.append(f"{name} is an event with no --on date; it will be dated "
                            f"by its source, which may be later than it happened")
        return on, None, warnings
    elif on:
        raise WriteError(f"{name} is not an event; use --valid-from/--valid-to")
    return valid_from, valid_to, warnings


def _json(obj: Any) -> str:
    import json
    return json.dumps(obj, sort_keys=True)


# ------------------------------------------------------------ merge / reject


ACTORS = ("user", "agent", "unknown")
SURFACES = ("cli", "mcp", "api")


def declared_actor(explicit: str | None = None, default: str = "unknown") -> str:
    """Who says they are acting: `--by`, else `ANALECTS_ACTOR`, else the surface's default.

    Declared, never verified (D44): Claude Code and a person run the same CLI,
    and nothing local can tell them apart. The log records the claim and says so.
    """
    if not explicit and not env("ACTOR"):
        # Someone who named an agent to act through has said who is acting (D47b).
        from .who import WhoError, whoami
        try:
            if whoami().agent:
                default = "agent"
        except WhoError:
            pass
    actor = (explicit or env("ACTOR") or default).strip().lower()
    if actor not in ACTORS:
        raise WriteError(f"--by must be one of {', '.join(ACTORS)}, not {actor!r}")
    return actor


def _review(via: str, root_id: str | None, actor: str | None, surface: str | None,
            why: str | None) -> dict:
    return {"via": via, "root_id": root_id, "actor": actor or declared_actor(),
            "surface": surface or "api", "why": why}


def merge(store: Store, ids: list[str] | None = None, *, changeset_id: str | None = None,
          all_: bool = False, schema: Schema | None = None,
          policy: str | None = None, confirm: list[str] | None = None,
          cfg=None, actor: str | None = None, surface: str | None = None,
          why: str | None = None, via: str | None = None,
          from_: str | None = None) -> dict[str, int]:
    """Merge staged rows. A row's dependencies are merged with it (D4).

    Naming ids is a person acting, so those rows merge. A bulk merge asks the
    write policy which rows may land on their own and which wait (D33); passing
    `policy="auto"` says the caller has already decided for all of them, which is
    what a bulk import does (D22). `confirm=["entity"]` is the same statement
    about one kind of row — "I have read the review of these" — which is how a
    person accepts eighty new sites without naming eighty ids (D33d). Entity
    merges wait either way (hard rule 4).

    Every row that lands is logged with who asked (`actor`, declared), through
    what (`surface`), how it was chosen (`via`) and the instruction acted on
    (`why`) — D44.

    `from_` (`ada`, `ada/tdlr`, `/tdlr`) merges everything one contributor has
    staged, under the same verdicts as a bulk merge (D47b).
    """
    counts: dict[str, int] = {}
    try:
        return _merge(store, ids, changeset_id=changeset_id, all_=all_, schema=schema,
                      policy=policy, confirm=confirm, cfg=cfg, actor=actor,
                      surface=surface, why=why, via=via, from_=from_, counts=counts)
    finally:
        store.close_decided()


def _merge(store, ids, *, changeset_id, all_, schema, policy, confirm, cfg, actor,
           surface, why, via, from_, counts) -> dict[str, int]:
    if ids:
        merged_entities: set[str] = set()
        for id_ in ids:
            found = store.find_staged(id_)
            if found is None:
                raise WriteError(f"{id_} is not a staged row")
            table, row = found
            if row.status != "staged":
                raise WriteError(f"{id_} is already {row.status}")
            review = _review(via or "named", row.id, actor, surface, why)
            reverting = table == "decisions" and row.kind == "revert"
            if reverting:
                from .revert import revert_targets
                revert_targets(store, row.a_id)     # refuses before anything lands
            for t, i in _with_dependencies(store, table, row):
                store.set_status(t, i, "merged", review)
                counts[t] = counts.get(t, 0) + 1
                if t == "entities":
                    merged_entities.add(i)
            if reverting:
                # D49e: a merged revert rejects what the changeset had merged
                from .revert import apply_revert
                for t, n in apply_revert(store, row, review).items():
                    counts[f"reverted {t}"] = counts.get(f"reverted {t}", 0) + n
        if merged_entities and schema is not None:
            counts = _release(store, schema, counts, cfg,
                              _review("release", None, actor, surface, why),
                              entities=merged_entities)
        return counts

    if not (all_ or changeset_id or from_):
        raise WriteError("say what to merge: an id, --changeset <id>, --from <who>, or --all")
    if all_ and (changeset_id or from_):
        # --all is every waiting row in the graph; it never narrows (D33g)
        raise WriteError("--all merges every waiting row in the graph, not one changeset "
                         "or contributor: drop --all to merge "
                         + ("--changeset " + changeset_id if changeset_id else "--from " + from_))

    if all_:
        staged = store.staged(None)
    elif from_:
        staged = _pull_events(store, store.staged(_owned(store, from_)))
    else:
        staged = _pull_events(store, store.staged(changeset_id))

    review = _review(via or ("import" if policy == "auto" else "policy"), None,
                     actor, surface, why)
    verdicts = {}
    if policy != "auto" and schema is not None:
        from .policy import decide
        verdicts = decide(store, schema, staged, cfg, confirm=confirm)

    for table in STAGED_TABLES:              # events first: others depend on them
        for row in staged.get(table, []):
            # Hard rule 4: an entity merge (or unmerge) waits for a human to merge
            # it by id; a bulk merge leaves it staged (D20b).
            if table == "decisions" and row.kind in ("same_as", "unmerge", "revert"):
                counts["held for confirmation"] = counts.get("held for confirmation", 0) + 1
                continue
            verdict = verdicts.get(row.id)
            if verdict is not None and verdict.action != "auto":
                counts["held for review"] = counts.get("held for review", 0) + 1
                continue
            store.set_status(table, row.id, "merged", review)
            counts[table] = counts.get(table, 0) + 1
    for last in ("held for review", "held for confirmation"):   # report these last
        if last in counts:
            counts[last] = counts.pop(last)
    return counts


def _owned(store: Store, spec: str) -> list[str]:
    from .who import WhoError
    try:
        found = store.changesets_from(spec)
    except WhoError as exc:
        raise WriteError(str(exc)) from exc
    if not found:
        raise WriteError(f"nothing has been staged by {spec!r}")
    return found


def _pull_events(store: Store, staged: dict[str, list[Row]]) -> dict[str, list[Row]]:
    """Bring along staged events that rows in this selection cite from elsewhere.

    Events are shared: a second agent quoting the same passage reuses the first
    agent's event (D15), which may still be staged in the first agent's
    changeset. Landing the second agent's claim without it would leave a merged
    claim citing a staged event.
    """
    have = {r.id for r in staged.get("events", [])}
    extra: list[Row] = []
    for table in ("claims", "coverage", "closures", "entities", "decisions"):
        for row in staged.get(table, []):
            ev_id = row.get("event_id") or row.get("created_from")
            if not ev_id or ev_id in have:
                continue
            event = store.get("events", ev_id)
            if event is not None and event.status == "staged":
                have.add(ev_id)
                extra.append(event)
    if extra:
        staged = {**staged, "events": staged.get("events", []) + extra}
    return staged


def _release(store: Store, schema: Schema, counts: dict[str, int],
             cfg=None, review: dict | None = None,
             entities: set[str] | None = None) -> dict[str, int]:
    """Merge rows that were waiting only on an entity a person has now confirmed.

    A claim is a statement about an entity, so it cannot land before the entity
    does (D33d). The other side of that rule: confirming the entity has to bring
    its claims with it, or a person would confirm a site and find it empty.

    Only the claims about the entities just confirmed. Until slice 34 this read
    every staged claim in the graph, so confirming one site merged a claim on
    another entity, in another person's changeset, that was itself still waiting.
    """
    from .policy import decide
    for row in store.staged(None).get("claims", []):
        if entities is not None and row.entity_id not in entities:
            continue
        verdict = decide(store, schema, {"claims": [row]}, cfg).get(row.id)
        if verdict is not None and verdict.action == "auto":
            store.set_status("claims", row.id, "merged", review)
            counts["claims"] = counts.get("claims", 0) + 1
    return counts


def _with_dependencies(store: Store, table: str, row: Row) -> list[tuple[str, str]]:
    """A claim needs its event and entity; an entity needs the event that created it."""
    out: list[tuple[str, str]] = []
    if table == "claims":
        event = store.get("events", row.event_id)
        if event and event.status == "staged":
            out.append(("events", event.id))
        entity = store.get("entities", row.entity_id)
        if entity and entity.status == "staged":
            out.extend(_with_dependencies(store, "entities", entity))
    elif table == "entities" and row.get("created_from"):
        event = store.get("events", row.created_from)
        if event and event.status == "staged":
            out.append(("events", event.id))
    elif table in ("truths", "questions", "deferred") and row.get("entity_id"):
        entity = store.get("entities", row.entity_id)
        if entity and entity.status == "staged":
            out.extend(_with_dependencies(store, "entities", entity))
    elif table == "decisions":
        for key in ("a_id", "b_id"):
            entity = store.get("entities", row.get(key) or "")
            if entity and entity.status == "staged":
                out.extend(_with_dependencies(store, "entities", entity))
        if row.get("event_id"):
            event = store.get("events", row.event_id)
            if event and event.status == "staged":
                out.append(("events", event.id))
        if row.kind == "unmerge":
            target = store.get("decisions", row.b_id)
            if target and target.status == "staged":
                out.append(("decisions", target.id))
    elif table == "coverage":
        event = store.get("events", row.event_id)
        if event and event.status == "staged":
            out.append(("events", event.id))
    elif table == "closures":
        found = store.find_staged(row.target_id)
        if found and found[1].status == "staged":
            out.extend(_with_dependencies(store, *found))
        if row.get("event_id"):
            event = store.get("events", row.event_id)
            if event and event.status == "staged":
                out.append(("events", event.id))
    out.append((table, row.id))
    seen: set[tuple[str, str]] = set()
    return [x for x in out if not (x in seen or seen.add(x))]


def reject(store: Store, id_: str, why: str | None = None, *, actor: str | None = None,
           surface: str | None = None) -> dict[str, int]:
    """Reject a staged row and everything that depends on it. Rows are kept,
    and so is the reason: before D44 `why` was accepted here and thrown away."""
    found = store.find_staged(id_)
    if found is None:
        raise WriteError(f"{id_} is not a staged row")
    table, row = found
    if row.status != "staged":
        raise WriteError(f"{id_} is already {row.status}")

    counts: dict[str, int] = {}
    targets = [(table, row.id)] + _dependents(store, table, row.id)
    review = _review("named", row.id, actor, surface, why)
    for t, i in targets:
        store.set_status(t, i, "rejected", review)
        counts[t] = counts.get(t, 0) + 1
    store.close_decided()
    return counts


def reject_from(store: Store, spec: str, why: str | None = None, *,
                actor: str | None = None, surface: str | None = None) -> dict[str, int]:
    """Reject everything one contributor has staged, as one decision (D47b).

    Dependents go with them, as for any rejection — including another
    contributor's claim that cites an event this one staged. Those are counted
    separately, so a person sees that a rejection reached past the agent named.
    """
    mine = set(_owned(store, spec))
    counts: dict[str, int] = {}
    others = 0
    for table in STAGED_TABLES:
        for row in store.staged(sorted(mine)).get(table, []):
            current = store.get(table, row.id)
            if current is None or current.status != "staged":
                continue                    # already went with something rejected
            targets = [(table, row.id)] + _dependents(store, table, row.id)
            review = _review("named", row.id, actor, surface, why)
            for t, i in targets:
                if store.get(t, i).status != "staged":
                    continue
                store.set_status(t, i, "rejected", review)
                counts[t] = counts.get(t, 0) + 1
                if store.get(t, i).changeset_id not in mine:
                    others += 1
    if others:
        counts["from other contributors"] = others
    store.close_decided()
    return counts


def _dependents(store: Store, table: str, id_: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if table == "events":
        for claim in store.query(
                "SELECT * FROM claims WHERE event_id=? AND status='staged'", (id_,)):
            out.append(("claims", claim.id))
        for closure in store.query(
                "SELECT * FROM closures WHERE event_id=? AND status='staged'", (id_,)):
            out.append(("closures", closure.id))
        for cov in store.query(
                "SELECT * FROM coverage WHERE event_id=? AND status='staged'", (id_,)):
            out.append(("coverage", cov.id))
        for entity in store.query(
                "SELECT * FROM entities WHERE created_from=? AND status='staged'", (id_,)):
            out.append(("entities", entity.id))
            out.extend(_dependents(store, "entities", entity.id))
    elif table == "entities":
        for claim in store.query(
                "SELECT * FROM claims WHERE entity_id=? AND status='staged'", (id_,)):
            out.append(("claims", claim.id))
        for dependent in ("truths", "questions", "deferred"):
            for row in store.query(
                    f"SELECT * FROM {dependent} WHERE entity_id=? AND status='staged'",
                    (id_,)):
                out.append((dependent, row.id))
                out.extend(_dependents(store, dependent, row.id))
    elif table in ("questions", "deferred"):
        for closure in store.query(
                "SELECT * FROM closures WHERE target_id=? AND status='staged'", (id_,)):
            out.append(("closures", closure.id))
    seen: set[tuple[str, str]] = set()
    return [x for x in out if not (x in seen or seen.add(x))]


# ------------------------------------------------------------------ lookups


def _require_event(store: Store, id_: str) -> Row:
    event = store.get("events", id_)
    if event is None:
        raise WriteError(f"no event {id_}. Stage one with `analects add event` first — "
                         f"every claim cites an event (hard rule 1).")
    if event.status == "rejected":
        raise WriteError(f"event {id_} was rejected; it cannot support new claims")
    return event


def _require_entity(store: Store, id_: str) -> Row:
    entity = store.get("entities", id_)
    if entity is None:
        raise WriteError(f"no entity {id_}")
    if entity.status == "rejected":
        raise WriteError(f"entity {id_} was rejected")
    return entity


def resolve_ref(store: Store, schema: Schema, ref: str,
                type_name: str | None = None) -> str:
    """Accept an entity id, or an exact name among staged + merged entities.

    Fuzzy resolution is `analects find` (slice 4); this is only so a human can type a
    name at the CLI without copying ULIDs.
    """
    from .identity import canonical
    if store.get("entities", ref) is not None:
        return canonical(store, ref)

    fields = schema.name_fields(type_name)
    placeholders = ",".join("?" for _ in fields)
    sql = (f"SELECT e.id AS id, e.type AS type FROM entities e "
           f"JOIN claims c ON c.entity_id = e.id "
           f"WHERE c.property IN ({placeholders}) "
           f"AND lower(json_extract(c.value,'$.value'))=? "
           f"AND e.status!='rejected' AND c.status!='rejected'")
    params: list[Any] = [*fields, ref.lower()]
    if type_name:
        sql += " AND e.type=?"
        params.append(type_name)
    rows = {}
    for row in store.query(sql, params):
        # only count a field that NAMES that particular type
        if row.type in schema.entities and \
                any(f in schema.name_fields(row.type) for f in fields):
            rows[row.id] = row.type

    if not rows:
        raise WriteError(
            f"no entity called {ref!r}. Check the name, or create it with "
            f"`analects add entity`.")
    rows = {canonical(store, i): t for i, t in rows.items()}   # merged names -> kept
    if len(rows) > 1:
        listed = ", ".join(f"{i} ({t})" for i, t in rows.items())
        raise WriteError(f"{ref!r} is ambiguous: {listed}. Use the id.")
    return next(iter(rows))
