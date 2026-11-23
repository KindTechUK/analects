"""Relations.

An edge is a claim whose value is an entity (D9b). That is the whole design: a
relation inherits valid ranges, contested handling, rumours, retraction, scoring
and history from the claims engine, because it IS a claim.

A relationship is stored once, in the canonical direction (D9). Writing it under
an `inverse_of` alias simply swaps subject and object before storing, so
`site --has_permit--> permit` and `permit --for--> site` are the same row, and
both ends can read it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..ids import new_id
from ..packs.loader import CLAIM_KINDS, EdgeRef, PackError, PropertySpec, Schema
from .store import Row, Store, utcnow
from .writes import WriteError, WriteResult, _require_entity, _require_event


def edge_property_spec(ref: EdgeRef) -> PropertySpec:
    """A shim so the claims engine treats an edge exactly like a property.

    Everything downstream — grouping, scoring, retraction, as-of — then works on
    relations with no special cases.
    """
    return PropertySpec(type="entity_ref", value_shape="point",
                        temporal=ref.spec.temporal, multi=ref.spec.multi,
                        description=ref.spec.description)


@dataclass
class RelationView:
    """One edge as seen from one entity, in the direction that entity reads it."""

    display: str
    direction: str              # "out" | "in"
    other_id: str
    other_type: str
    other_label: str
    claim: Row

    @property
    def attributes(self) -> dict:
        return json.loads(self.claim.value).get("attributes") or {}


def add_relation(store: Store, schema: Schema, *, subject: str, edge: str,
                 object_: str, from_event: str, kind: str = "stated",
                 attributes: dict[str, str] | None = None,
                 method: str | None = None, retract: bool = False,
                 valid_from: str | None = None, valid_to: str | None = None,
                 on: str | None = None,
                 ended_on: str | None = None, ended_by: str | None = None,
                 changeset_id: str | None = None) -> WriteResult:
    """Stage a relation. `subject --edge--> object_`, stored canonically."""
    subject_row = _require_entity(store, subject)
    object_row = _require_entity(store, object_)
    event = _require_event(store, from_event)
    warnings: list[str] = []

    try:
        ref = schema.edge(subject_row.type, edge)
    except PackError as exc:
        raise WriteError(str(exc)) from None

    if ref.flipped:
        subject_row, object_row = object_row, subject_row

    if subject_row.type != ref.subject_type:
        raise WriteError(
            f"{edge!r} is stored as {ref.subject_type}.{ref.edge}, so its subject "
            f"must be a {ref.subject_type}, not a {subject_row.type}")
    if object_row.type != ref.object_type:
        raise WriteError(
            f"{ref.subject_type}.{ref.edge} points at {ref.object_type}, "
            f"but {object_row.id} is a {object_row.type}")

    if kind not in CLAIM_KINDS:
        raise WriteError(f"unknown claim kind {kind!r}. "
                         f"Use one of: {', '.join(sorted(CLAIM_KINDS))}")
    if ref.spec.evidence_policy == "required" and kind == "derived":
        warnings.append(
            f"{ref.subject_type}.{ref.edge} is evidence_policy: required — a "
            f"derived relation needs a source that states it, not an inference")

    attributes = _check_attributes(ref, attributes)

    from .writes import check_ending, check_range, check_time
    valid_to, ended = check_ending(ref.edge, ref.spec.temporal, ended_on=ended_on,
                                   ended_by=ended_by, valid_to=valid_to,
                                   retract=retract, kind=kind)
    valid_from, valid_to, time_warnings = check_time(
        ref.edge, ref.spec.temporal, valid_from=valid_from, valid_to=valid_to, on=on)
    warnings += time_warnings
    check_range(valid_from, valid_to)

    value = {
        "value": object_row.id,
        "ref": True,
        "raw": object_,
        "label": entity_label(store, object_row.id, schema),
        "type": object_row.type,
    }
    if attributes:
        value["attributes"] = attributes

    source = store.get("sources", event.source_id)
    recorded_at = source.get("published_at") or event.get("observed_at") or utcnow()[:10]

    from .writes import _same_claim
    stored = json.dumps(value, sort_keys=True)
    existing = _same_claim(store, subject_row.id, ref.edge, stored, kind, event.id,
                           valid_from, valid_to, None, retract, method, ended)
    if existing:
        # the same relation, from the same event: nothing new to say (D31d)
        return WriteResult(existing.id, "relation", reused=True, warnings=warnings)

    cs_id = changeset_id or store.open_changeset()

    claim_id = store.insert("claims", {
        "id": new_id("claim"),
        "entity_id": subject_row.id,
        "property": ref.edge,
        "value": stored,
        "kind": kind,
        "retracted": int(retract),
        "event_id": event.id,
        "method": method,
        "inputs": None,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "ended": ended,
        "period": None,
        "recorded_at": recorded_at,
        "pack_version": schema.entity(subject_row.type).pack_version,
        "changeset_id": cs_id,
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(claim_id, "relation", warnings=warnings)


def _check_attributes(ref: EdgeRef, attributes: dict[str, str] | None) -> dict:
    declared = ref.spec.attributes or {}
    attributes = attributes or {}
    unknown = set(attributes) - set(declared)
    if unknown:
        known = ", ".join(sorted(declared)) or "none"
        raise WriteError(f"{ref.edge} has no attribute{'s' if len(unknown) > 1 else ''} "
                         f"{', '.join(sorted(unknown))}. Known: {known}")
    for name, value in attributes.items():
        allowed = declared[name]
        if allowed and value not in allowed:
            raise WriteError(f"{name}={value!r} is not allowed on {ref.edge}. "
                             f"Allowed: {', '.join(allowed)}")
    return attributes


def entity_label(store: Store, entity_id: str, schema: Schema | None = None) -> str:
    """What to call an entity: its FIRST name field, most recent claim.

    Name fields are tried in the pack's order, so `name` beats `aliases` — a
    person is "Alex Morgan", not whichever alias happened to be written in the
    same second (D12c).
    """
    entity = store.get("entities", entity_id)
    if entity is None:
        return entity_id
    fields = schema.name_fields(entity.type) if schema else ["name", "title",
                                                             "project_name", "summary"]
    for field_name in fields:
        rows = store.query(
            "SELECT * FROM claims WHERE entity_id=? AND property=? "
            "AND status!='rejected' AND retracted=0 ORDER BY created_at DESC LIMIT 1",
            (entity_id, field_name))
        if rows:
            return json.loads(rows[0].value).get("value", entity_id)
    return entity_id


def edge_claims(store: Store, schema: Schema, entity_id: str, entity_type: str, *,
                include_staged: bool = False) -> tuple[dict[str, list[Row]],
                                                       dict[str, list[Row]]]:
    """Claims where this entity is the subject, and where it is the object."""
    from .identity import canonical, members
    ids = members(store, entity_id)       # a merged entity reads as one (D20b)
    id_marks = ",".join("?" for _ in ids)
    statuses = ("merged", "staged") if include_staged else ("merged",)
    marks = ",".join("?" for _ in statuses)
    spec = schema.entity(entity_type)
    stored_edges = [name for name, edge in spec.edges.items() if not edge.is_alias]

    outgoing: dict[str, list[Row]] = {}
    if stored_edges:
        placeholders = ",".join("?" for _ in stored_edges)
        rows = store.query(
            f"SELECT * FROM claims WHERE entity_id IN ({id_marks}) "
            f"AND property IN ({placeholders}) AND status IN ({marks}) ORDER BY created_at",
            (*ids, *stored_edges, *statuses))
        for row in rows:
            outgoing.setdefault(row.property, []).append(row)

    incoming: dict[str, list[Row]] = {}
    for ref in schema.incoming_edges(entity_type):
        rows = store.query(
            f"SELECT c.* FROM claims c JOIN entities e ON e.id = c.entity_id "
            f"WHERE c.property=? AND e.type=? AND c.status IN ({marks}) "
            f"AND json_extract(c.value, '$.value') IN ({id_marks}) ORDER BY c.created_at",
            (ref.edge, ref.subject_type, *statuses, *ids))
        # a relation FROM an entity that was merged away is read from its kept entity
        rows = [r for r in rows if canonical(store, r.entity_id) == r.entity_id
                or canonical(store, r.entity_id) not in ids]
        if rows:
            incoming.setdefault(f"{ref.subject_type}.{ref.edge}", []).extend(rows)
    return outgoing, incoming


def display_name(schema: Schema, entity_type: str, subject_type: str,
                 edge: str) -> str:
    """What this entity calls an incoming edge: its alias, else `<- type.edge`."""
    alias = schema.alias_for(entity_type, subject_type, edge)
    return alias or f"← {subject_type}.{edge}"
