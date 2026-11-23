"""Reads: the current template for an entity, and the staged-work listing.

The current value is computed by claims.py under the supersede rule, not by
recency alone: a newer value must clear the confidence threshold or have two
independent sources before it replaces what is believed (D6a).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..packs.loader import Schema
from .claims import PropertyState, entity_state, history, relation_state
from .config import Config, load_config
from .scoring import days_old
from .store import Row, Store
from .values import render_value


@dataclass
class EntityView:
    entity: Row
    type_name: str
    state: dict[str, PropertyState]
    pending: dict[str, list[Row]] = field(default_factory=dict)
    on: date | None = None          # the date this view was computed for
    out_edges: dict[str, PropertyState] = field(default_factory=dict)
    in_edges: dict[str, PropertyState] = field(default_factory=dict)

    name_fields: tuple[str, ...] = ("name",)
    as_of: str | None = None
    known_at: str | None = None

    def name(self) -> str:
        """Entities are named by their pack's `name_fields` — a permit has a title."""
        for field_name in self.name_fields:
            state = self.state.get(field_name)
            if state and state.current:
                return render_value(state.current.stored)
        return self.entity.id


def get_entity(store: Store, schema: Schema, entity_id: str, *,
               include_staged: bool = False, as_of: str | None = None,
               known_at: str | None = None, cfg: Config | None = None,
               on: date | None = None) -> EntityView:
    entity = store.get("entities", entity_id)
    if entity is None:
        raise KeyError(entity_id)
    cfg = cfg or load_config()
    spec = schema.entity(entity.type)
    state = entity_state(store, spec, entity_id, cfg, include_staged=include_staged,
                         as_of=as_of, known_at=known_at, on=on)

    out_edges, in_edges = relation_state(
        store, schema, entity_id, entity.type, cfg, include_staged=include_staged,
        as_of=as_of, known_at=known_at, on=on)

    pending: dict[str, list[Row]] = {}
    if not include_staged:
        staged = store.query(
            "SELECT * FROM claims WHERE entity_id=? AND status='staged'", (entity_id,))
        if staged:
            pending["claims"] = staged
    return EntityView(entity, entity.type, state, pending, on, out_edges, in_edges,
                      tuple(spec.identity.name_fields) or ("name",), as_of, known_at)


def _conf(value) -> str:
    sources = value.independent_sources
    return f"({value.score:.2f}, {sources} source{'s' if sources != 1 else ''})"


def render_entity(view: EntityView, schema: Schema, cfg: Config | None = None) -> str:
    cfg = cfg or load_config()
    spec = schema.entity(view.type_name)
    lines = [f"{view.name()}  [{view.type_name}]  {view.entity.id}"]
    if view.entity.status != "merged":
        lines.append(f"  status: {view.entity.status} (not yet on the main graph)")

    # Render in the order the pack declares its properties (name, country,
    # status, capacity...), not the order claims happened to arrive in.
    order = {name: i for i, name in enumerate(spec.properties)}
    shown = [(n, s) for n, s in sorted(view.state.items(),
                                       key=lambda kv: order.get(kv[0], len(order)))
             if s.current or s.values or s.periods or s.rumours or s.projections
             or s.events]
    width = max((len(n) for n, _ in shown), default=0)

    for name, st in shown:
        for line in _property_lines(name, st, width, view.on,
                                    point_in_time=bool(view.as_of or view.known_at)):
            lines.append(line)

    if not shown:
        if view.as_of:
            lines.append(f"  (nothing was true of this entity on {view.as_of} — "
                         f"every claim we hold was recorded later)")
        elif view.known_at:
            lines.append(f"  (we knew nothing about this entity on {view.known_at})")
        else:
            lines.append("  (no merged claims yet)")

    # "required but missing" is about the graph's completeness, not about a
    # point-in-time question, so it is only meaningful for a plain read.
    if not (view.as_of or view.known_at):
        for prop_name in [n for n, p in spec.properties.items() if p.required]:
            # Missing means never stored. A former MP has house HISTORY and no
            # current house; that is correct, not a gap.
            if prop_name not in view.state:
                lines.append(f"  ! required property not stored: {prop_name}")

    edge_width = max((len(n) for n in list(view.out_edges) + list(view.in_edges)),
                     default=0)
    relation_lines = []
    for name, st in list(view.out_edges.items()) + list(view.in_edges.items()):
        relation_lines.extend(_relation_lines(name, st, edge_width))
    if relation_lines:                      # never print an empty section
        lines.append("  relations:")
        lines.extend(relation_lines)

    verify = [n for n, s in view.state.items() if s.needs_verifying]
    contested = [n for n, s in view.state.items() if s.is_contested]
    if verify:
        lines.append(f"  verify: {', '.join(verify)}")
    if contested:
        lines.append(f"  contested: {', '.join(contested)}")
    if view.pending.get("claims"):
        lines.append(f"  pending: {len(view.pending['claims'])} staged claim(s) — "
                     f"`analects review` to see them")
    return "\n".join(lines)


def _property_lines(name: str, st: PropertyState, width: int,
                    on: date | None = None, point_in_time: bool = False) -> list[str]:
    out: list[str] = []
    label = name.ljust(width)
    # A property with only rumours or projections still needs its name on the
    # first line, or the value reads as though it belonged to the row above.
    first_label = label
    def prefix() -> str:
        nonlocal first_label
        if first_label is not None:
            text, first_label = first_label, None
            return f"  {text}  "
        return f"  {' ' * width}  "

    if st.spec.multi:
        if st.values:
            rendered = ", ".join(render_value(v.stored) + _ending(v) for v in st.values)
            out.append(f"{prefix()}{rendered}")
        return out

    if st.events:
        shown = ", ".join(_event_text(v) for v in st.events[:EVENTS_SHOWN])
        out.append(f"{prefix()}{shown}")
        return out

    if st.periods:
        for period, value in sorted(st.periods.items()):
            out.append(f"{prefix()}{render_value(value.stored)}  [{period}] "
                       f"{_conf(value)}")
        return out

    if st.current:
        suffix = f"  {_conf(st.current)}"
        # A value we worked out must not read like one somebody published. A
        # division's `result` is arithmetic on the counts the API gives, and on
        # the page it looked exactly like the counts themselves (D35d). Marked
        # only when EVERY claim behind it is derived: one stated source and it
        # is a stated value that some working happens to agree with.
        if st.current.kinds == {"derived"}:
            suffix += "  [derived]"
        if st.current_is_unverified:
            suffix += "  [unverified]"
        # Staleness is relative to today; on a point-in-time read it is noise.
        if st.spec.max_age and not point_in_time:
            # D18: max_age counts from when the SOURCE was published, not from
            # when the fact became true — a party joined in 2001 and confirmed
            # by a record fetched today is not 9,000 days stale.
            age = days_old(st.current.newest_recorded, on)
            if age > st.spec.max_age:
                suffix += f"  [stale: {age}d]"
        out.append(f"{prefix()}{render_value(st.current.stored)}{suffix}"
                   f"{_ending(st.current)}")

    for value in st.unverified:
        out.append(f"{prefix()}! unverified update: {render_value(value.stored)} "
                   f"{_conf(value)} — {', '.join(value.domains)}")
    for value in st.contested:
        out.append(f"{prefix()}~ contested: {render_value(value.stored)} "
                   f"{_conf(value)} — {', '.join(value.domains)}")
    for value in st.rumours:
        out.append(f"{prefix()}? rumoured: {render_value(value.stored)} {_conf(value)}")
    # Several forecasts of the same value — a status projected "operational" at
    # each of three future dates — say one thing, so they print once (D32e).
    seen: set[str] = set()
    for value in st.projections:
        rendered = render_value(value.stored)
        if rendered in seen:
            continue
        seen.add(rendered)
        out.append(f"{prefix()}> expected: {rendered} {_conf(value)}")
    return out


EVENTS_SHOWN = 3


def _ending(value) -> str:
    """Read as of a date before a known upper bound: it held, and may have
    stopped by then (D52). An exact ending on a later date says nothing yet."""
    ended = value.ended
    return f"  [may have ended by {ended[0]}]" if ended and ended[1] == "by" else ""


def _event_text(value) -> str:
    return f"{render_value(value.stored)} \u2014 {value.newest[:10]}"


def _relation_lines(name: str, st: PropertyState, width: int) -> list[str]:
    out = []
    label = name.ljust(width)
    if st.events:
        shown = ", ".join(_event_text(v) for v in st.events[:EVENTS_SHOWN])
        more = len(st.events) - EVENTS_SHOWN
        suffix = f" (+{more} earlier)" if more > 0 else ""
        out.append(f"    {label}  {shown}{suffix}")
        for value in st.contested:
            out.append(f"    {' ' * width}  ~ conflicting record: "
                       f"{render_value(value.stored)} {_conf(value)}")
        return out
    values = st.values if st.spec.multi else ([st.current] if st.current else [])
    if values:
        rendered = ", ".join(render_value(v.stored) + _ending(v) for v in values)
        out.append(f"    {label}  {rendered}")
    elif st.unverified or st.contested or st.rumours:
        # An edge with nothing confirmed still needs its name on the line.
        # Without it the rumour below reads as a rumour about the edge ABOVE —
        # a speculative tenant looked like a speculative owner (D31h).
        out.append(f"    {label}  —")
    for value in st.unverified:
        out.append(f"    {' ' * width}  ! unverified: {render_value(value.stored)} "
                   f"{_conf(value)}")
    for value in st.contested:
        out.append(f"    {' ' * width}  ~ contested: {render_value(value.stored)} "
                   f"{_conf(value)}")
    for value in st.rumours:
        out.append(f"    {' ' * width}  ? rumoured: {render_value(value.stored)} "
                   f"{_conf(value)}")
    return out


def _relations_json(edges: dict[str, PropertyState]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, st in edges.items():
        if st.events:
            out[name] = {"events": [
                {"id": v.stored["value"], "label": v.stored.get("label"),
                 "date": v.newest[:10], "attributes": v.stored.get("attributes"),
                 "score": round(v.score, 3)} for v in st.events]}
            if st.contested:
                out[name]["conflicting"] = [
                    {"id": v.stored["value"], "attributes": v.stored.get("attributes"),
                     "score": round(v.score, 3)} for v in st.contested]
            continue
        values = st.values if st.spec.multi else ([st.current] if st.current else [])
        entry: dict[str, Any] = {"values": [
            {"id": v.stored["value"], "label": v.stored.get("label"),
             "type": v.stored.get("type"), "attributes": v.stored.get("attributes"),
             "score": round(v.score, 3), **_ending_json(v)} for v in values]}
        if st.contested:
            entry["contested"] = [{"id": v.stored["value"],
                                   "label": v.stored.get("label"),
                                   "score": round(v.score, 3)} for v in st.contested]
        if st.unverified:
            entry["unverified"] = [{"id": v.stored["value"],
                                    "label": v.stored.get("label"),
                                    "score": round(v.score, 3)} for v in st.unverified]
        if st.rumours:
            entry["rumours"] = [{"id": v.stored["value"],
                                 "label": v.stored.get("label"),
                                 "score": round(v.score, 3)} for v in st.rumours]
        out[name] = entry
    return out


def _ending_json(value) -> dict[str, Any]:
    """The JSON twin of `_ending`: read before an upper bound, it may be over (D52)."""
    ended = value.ended
    return {"may_have_ended_by": ended[0]} if ended and ended[1] == "by" else {}


def entity_json(store: Store, view: EntityView) -> dict[str, Any]:
    props = {}
    for name, st in view.state.items():
        if st.spec.multi:
            if st.values:
                props[name] = {"values": [v.stored for v in st.values],
                               "scores": [round(v.score, 3) for v in st.values]}
            continue
        if st.periods:
            props[name] = {"periods": {p: v.stored for p, v in st.periods.items()}}
            continue
        if not (st.current or st.rumours or st.projections):
            continue
        entry: dict[str, Any] = {}
        if st.current:
            entry.update(
                value=st.current.stored,
                score=round(st.current.score, 3),
                independent_sources=st.current.independent_sources,
                kinds=sorted(st.current.kinds),
                unverified=st.current_is_unverified,
                claim_ids=[e.claim.id for e in st.current.evidence],
                **_ending_json(st.current),
            )
        if st.unverified:
            entry["unverified_updates"] = [
                {"value": v.stored, "score": round(v.score, 3),
                 "sources": v.domains} for v in st.unverified]
        if st.contested:
            entry["contested"] = [
                {"value": v.stored, "score": round(v.score, 3),
                 "sources": v.domains} for v in st.contested]
        if st.rumours:
            entry["rumours"] = [{"value": v.stored, "score": round(v.score, 3)}
                                for v in st.rumours]
        if st.projections:
            entry["projections"] = [{"value": v.stored, "score": round(v.score, 3)}
                                    for v in st.projections]
        props[name] = entry
    return {
        "id": view.entity.id,
        "type": view.type_name,
        "status": view.entity.status,
        "properties": props,
        "relations": {"out": _relations_json(view.out_edges),
                      "in": _relations_json(view.in_edges)},
        "pending_claims": len(view.pending.get("claims", [])),
    }


def render_history(rows: list[dict]) -> str:
    if not rows:
        return "no claims for that property."
    lines = []
    for row in rows:
        marks = []
        if row["kind"] != "stated":
            marks.append(row["kind"])
        if row["retraction"]:
            marks.append("retraction")
        if row.get("ended"):
            marks.append(f"ended {'by ' if row['ended'] == 'by' else ''}{row['valid_to']}")
        if not row["quote_verified"]:
            marks.append("quote unchecked")
        if row["status"] != "merged":
            marks.append(row["status"])
        mark = f"  [{', '.join(marks)}]" if marks else ""
        period = f"  period {row['period']}" if row.get("period") else ""
        valid = ""
        if row.get("valid_from") or row.get("valid_to"):
            valid = f"  valid {row.get('valid_from') or '…'}–{row.get('valid_to') or '…'}"
        lines.append(
            f"{row['effective']}  {render_value(row['value'])}{mark}{period}{valid}")
        lines.append(f"    {row['source']} ({row['source_type']}, w={row['weight']}) "
                     f"{row['locator']}: \u201c{_trim(row['quote'])}\u201d")
        if row.get("method"):
            lines.append(f"    method: {row['method']}")
    return "\n".join(lines)


# ------------------------------------------------------------------- review


def review(store: Store, changeset_id: str | None = None) -> list[dict[str, Any]]:
    """Staged work, grouped by changeset. The full review UX is slice 6."""
    staged = store.staged(changeset_id)
    by_cs: dict[str, dict[str, list[Row]]] = {}
    for table, rows in staged.items():
        for row in rows:
            by_cs.setdefault(row.changeset_id, {}).setdefault(table, []).append(row)

    out = []
    for cs_id, tables in by_cs.items():
        cs = store.get("changesets", cs_id)
        out.append({
            "changeset": cs_id,
            "opened_at": cs.opened_at if cs else None,
            "counts": {t: len(rows) for t, rows in tables.items()},
            "rows": tables,
        })
    return out


def render_review(store: Store, groups: list[dict[str, Any]]) -> str:
    if not groups:
        return "nothing staged."
    lines = []
    for group in groups:
        counts = ", ".join(f"{n} {t}" for t, n in group["counts"].items())
        lines.append(f"{group['changeset']}  ({counts})")
        for table, rows in group["rows"].items():
            for row in rows:
                lines.append(f"  {_describe(store, table, row)}")
        lines.append("")
    lines.append("`analects merge --changeset <id>` to apply, "
                 "`analects reject <id> --why \"...\"` to drop one.")
    return "\n".join(lines)


def _describe(store: Store, table: str, row: Row) -> str:
    if table == "events":
        src = store.get("sources", row.source_id)
        flag = "" if row.quote_verified else "  [quote unverified]"
        return (f"{row.id}  event  {src.domain} {row.locator} "
                f"\u201c{_trim(row.quote)}\u201d{flag}")
    if table == "entities":
        return f"{row.id}  entity  {row.type}"
    if table == "claims":
        value = render_value(json.loads(row.value))
        marks = []
        if row.kind != "stated":
            marks.append(row.kind)
        if row.retracted:
            marks.append("retraction")
        if row.get("ended"):
            marks.append(f"ended {'by ' if row.ended == 'by' else ''}{row.valid_to}")
        mark = f" [{', '.join(marks)}]" if marks else ""
        return f"{row.id}  claim  {row.entity_id} {row.property}={value}{mark}"
    if table == "truths":
        return f"{row.id}  truth  {row.entity_id} \u201c{_trim(row.text)}\u201d"
    if table == "deferred":
        where = f" near {row.entity_id}" if row.get("entity_id") else ""
        return f"{row.id}  deferred ({row.reason}){where} \u201c{_trim(row.text)}\u201d"
    if table == "questions":
        return f"{row.id}  question  {row.entity_id} \u201c{_trim(row.text)}\u201d"
    if table == "decisions":
        from .relations import entity_label
        if row.kind == "revert":
            cs = store.get("changesets", row.a_id)
            label = f" \u201c{_trim(cs.label or '', 40)}\u201d" if cs and cs.label else ""
            return (f"{row.id}  REVERT {row.a_id}{label}  [waits for `analects merge {row.id}`]  "
                    f"{_trim(row.why or '', 50)}")
        a = entity_label(store, row.a_id)
        if row.kind == "same_as":
            b = entity_label(store, row.b_id)
            return (f"{row.id}  MERGE {a!r} ({row.a_id}) into {b!r} ({row.b_id})  "
                    f"[waits for `analects merge {row.id}`]  {_trim(row.why or '', 50)}")
        if row.kind == "unmerge":
            return f"{row.id}  UNMERGE {row.b_id}  [waits for `analects merge {row.id}`]"
        return f"{row.id}  not-same {a!r} / {entity_label(store, row.b_id)!r}"
    if table == "closures":
        detail = row.get("into_id") or row.get("event_id") or row.get("why") or ""
        return f"{row.id}  {row.kind}  {row.target_id} {_trim(str(detail), 40)}"
    if table == "coverage":
        qual = f" {row.qualifier}" if row.get("qualifier") else ""
        return f"{row.id}  coverage  {row.scope}: {row.count}{qual}"
    return f"{row.id}  {table}"


def _trim(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


__all__ = ["EntityView", "entity_json", "get_entity", "history", "render_entity",
           "render_history", "render_review", "review"]


def held_values(store: Store, schema: Schema, entity_id: str, prop: str, *,
                include_staged: bool = True, cfg: Config | None = None) -> list[tuple[Any, str]]:
    """Each value an entity holds for one property or edge now, with a claim behind
    it: the engine's own reading (D63), so an entity merged into another, a
    retraction and a superseded value are accounted for. Staged work counts by
    default: an importer reads what it has just written before any of it merges."""
    from .identity import canonical
    eid = canonical(store, entity_id)
    entity = store.get("entities", eid)
    if entity is None:
        return []
    cfg = cfg or load_config()
    spec = schema.entity(entity.type)
    if prop in spec.edges:
        # an inverse edge (a site's `has_permit`) is read from the other end
        out_, in_ = relation_state(store, schema, eid, entity.type, cfg,
                                   include_staged=include_staged)
        state = (in_ if getattr(spec.edges[prop], "inverse_of", None) else out_).get(prop)
    else:
        state = entity_state(store, spec, eid, cfg, include_staged=include_staged).get(prop)
    if state is None:
        return []
    held = [state.current] if state.current is not None else []
    held += [v for v in (state.values or []) if v is not state.current]
    held += list(state.events or [])
    return [(v.stored.get("value"), v.evidence[-1].claim.id) for v in held if v.evidence]


def value_of(store: Store, schema: Schema, entity_id: str, prop: str, **kw) -> Any:
    """The one value an entity holds for a property now, or None (see held_values)."""
    got = held_values(store, schema, entity_id, prop, **kw)
    return got[0][0] if got else None
