"""Ops batches: many writes as one unit, with references between them.

An ops batch is a list of write operations in the order they should be applied.
Anything a batch creates can be named and used by a later op in the same batch,
so a whole site — its event, the entity, its claims and its relations — arrives
in one call, before any of it has an id a caller could have known in advance:

    [{"op": "event",  "as": "$e", "source": "...", "type": "aggregator",
      "locator": "row 6", "quote": "...", "text_file": "epoch.csv"},
     {"op": "entity", "as": "$site", "type": "data_center", "from": "$e",
      "fields": {"name": "Colossus 2", "country": "US"}},
     {"op": "claim",  "entity": "$site", "property": "it_power_mw",
      "value": "946", "from": "$e", "valid_from": "2026-06-15"}]

Two rules make `$name` unambiguous (D4b, D31b):

1. A reference is an identifier: `$site` is a reference, `$3.4bn` is money.
2. A reference is only read in a position that takes one — `entity`, `from`,
   `subject`, `object`, `inputs`, edge targets and the like. A `$` inside a
   quote or a value is left exactly as it was written.

A batch is atomic (D31): if any op fails, none of them lands. That matters
because rows are append-only — a half-applied batch could not be tidied up, only
rejected row by row. Callers that want per-record resilience send one batch per
record, which is what `analects import` does.

This module is also the single write dispatcher: the CLI, the MCP `write` tool
and imports all come through `apply_op`, so the surfaces cannot drift (D17).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..packs.loader import Schema
from .brief import watch_add, watch_rm
from .identity import merge_entities, not_same, unmerge
from .notes import ask, close, defer, set_truth
from .relations import add_relation
from .sources import SourceError, add_event
from .store import Store
from .writes import WriteError, add_claim, add_entity, resolve_ref

REF = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\Z")

#: Arguments that name another row. Only these are searched for `$name`, so a
#: value, quote or reason may contain a `$` without being rewritten (D31b).
REFERENCE_FIELDS = frozenset({
    "entity", "from", "subject", "object", "into", "a", "b", "id", "target",
})
#: Reference arguments that carry a list or a dict of references rather than one.
REFERENCE_LISTS = frozenset({"inputs", "ids"})
REFERENCE_MAPS = frozenset({"edges"})

OPS = ("event", "entity", "claim", "relation", "truth", "defer", "defer_resolve",
       "defer_drop", "ask", "answer", "watch_add", "watch_rm", "merge_entities",
       "unmerge", "not_same", "coverage")


class OpsError(Exception):
    """A batch could not be applied. The message names the op that stopped it.

    `cause` is the error the op itself raised, so a caller can still tell a
    resolver stand-off from a malformed op without reading the message.
    """

    def __init__(self, message: str, cause: Exception | None = None,
                 index: int | None = None):
        super().__init__(message)
        self.cause = cause
        self.index = index                # 1-based position of the op that failed


@dataclass
class OpResult:
    op: str
    id: str | None = None
    kind: str | None = None
    reused: bool = False
    warnings: list[str] = field(default_factory=list)

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"op": self.op}
        if self.id:
            out["id"] = self.id
        if self.kind:
            out["kind"] = self.kind
        if self.reused:
            out["reused"] = True
        if self.warnings:
            out["warnings"] = self.warnings
        return out


@dataclass
class OpsResult:
    results: list[OpResult]
    refs: dict[str, str]
    changeset_id: str

    @property
    def warnings(self) -> list[str]:
        return [w for r in self.results for w in r.warnings]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.op] = out.get(r.op, 0) + 1
        return out

    def json(self) -> dict[str, Any]:
        return {"changeset": self.changeset_id, "counts": self.counts(),
                "refs": self.refs, "ops": [r.json() for r in self.results]}


# ------------------------------------------------------------- references


def _resolve_refs(op: dict[str, Any], refs: dict[str, str], where: str) -> dict[str, Any]:
    """Replace `$name` with the id it was bound to, in reference positions only."""
    def one(value: Any, key: str) -> Any:
        if not isinstance(value, str) or not REF.fullmatch(value.strip()):
            return value
        name = value.strip()
        if name not in refs:
            known = ", ".join(sorted(refs)) or "nothing yet"
            raise OpsError(f"{where}: {key}={name} is not defined in this batch. "
                           f"Bound so far: {known}. An op defines a name with "
                           f'"as": "{name}".')
        return refs[name]

    out = dict(op)
    for key, value in op.items():
        if key in REFERENCE_FIELDS:
            out[key] = one(value, key)
        elif key in REFERENCE_LISTS and isinstance(value, list):
            out[key] = [one(v, key) for v in value]
        elif key in REFERENCE_MAPS and isinstance(value, dict):
            out[key] = {k: one(v, f"{key}.{k}") for k, v in value.items()}
    # a comma-separated list of candidates may name batch-local entities too
    rejected = op.get("rejected_candidates")
    if isinstance(rejected, str):
        out["rejected_candidates"] = ",".join(
            one(part.strip(), "rejected_candidates") for part in rejected.split(","))
    return out


# --------------------------------------------------------------- one op


def apply_op(store: Store, schema: Schema, op: dict[str, Any], *,
             changeset_id: str | None = None) -> OpResult:
    """Apply one write. The op name and its arguments are the MCP `write` shape."""
    name = op.get("op")
    if name not in OPS:
        raise OpsError(f"unknown write op {name!r}. Known: {', '.join(OPS)}")
    kw = {k: v for k, v in op.items() if v is not None and k not in ("op", "as")}
    # `from` is a Python keyword; the MCP tool parameter is `from_event`
    if "from" not in kw and "from_event" in kw:
        kw["from"] = kw.pop("from_event")
    cs = changeset_id

    def ref(key: str, type_name: str | None = None) -> str:
        value = kw[key]
        return (value if store.get("entities", value)
                else resolve_ref(store, schema, value, type_name))

    if name == "event":
        text = kw.get("text")
        if text is None and kw.get("text_file"):
            text = Path(kw["text_file"]).read_text()
        if text is None and kw.get("fetch"):
            # The one place a fetch can happen, so every surface gets the same
            # gate and the same refusal (D39).
            from .fetch import fetch as fetch_page
            text = fetch_page(kw["source"], cfg=kw.get("cfg"))
        event, reused, warnings = add_event(
            store, schema.source_types, url=kw["source"], source_type=kw["type"],
            locator=kw["locator"], quote=kw["quote"], text=text,
            published_at=kw.get("published_at"), publisher=kw.get("publisher"),
            observed_at=kw.get("observed_at"), changeset_id=cs)
        return OpResult("event", event.id, "event", reused, warnings)

    if name == "entity":
        result = add_entity(store, schema, type_name=kw["type"],
                            fields=kw.get("fields") or {},
                            edges=kw.get("edges") or {}, from_event=kw["from"],
                            rejected_candidates=kw.get("rejected_candidates"),
                            changeset_id=cs)
    elif name == "claim":
        result = add_claim(store, schema, entity_id=ref("entity"),
                           prop=kw["property"], raw=str(kw["value"]),
                           from_event=kw["from"], kind=kw.get("kind", "stated"),
                           method=kw.get("method"), inputs=kw.get("inputs"),
                           low=kw.get("low"), high=kw.get("high"),
                           retract=kw.get("retract", False),
                           valid_from=kw.get("valid_from"), valid_to=kw.get("valid_to"),
                           period=kw.get("period"), on=kw.get("on"),
                           ended_on=kw.get("ended_on"), ended_by=kw.get("ended_by"),
                           changeset_id=cs)
    elif name == "relation":
        result = add_relation(store, schema, subject=ref("subject"),
                              edge=kw["edge"], object_=ref("object"),
                              from_event=kw["from"], kind=kw.get("kind", "stated"),
                              attributes=kw.get("attributes"), method=kw.get("method"),
                              retract=kw.get("retract", False),
                              valid_from=kw.get("valid_from"),
                              valid_to=kw.get("valid_to"), on=kw.get("on"),
                              ended_on=kw.get("ended_on"), ended_by=kw.get("ended_by"),
                              changeset_id=cs)
    elif name == "truth":
        result = set_truth(store, entity_id=ref("entity"), text=kw["text"],
                           changeset_id=cs)
    elif name == "defer":
        result = defer(store, text=kw["text"], reason=kw["reason"],
                       source_url=kw.get("source"),
                       entity_id=ref("entity") if kw.get("entity") else None,
                       changeset_id=cs)
    elif name == "defer_resolve":
        result = close(store, target_id=kw["id"], kind="resolved",
                       into_id=kw.get("into"), changeset_id=cs)
    elif name == "defer_drop":
        result = close(store, target_id=kw["id"], kind="dropped", why=kw.get("why"),
                       changeset_id=cs)
    elif name == "ask":
        result = ask(store, entity_id=ref("entity"), text=kw["text"], changeset_id=cs)
    elif name == "answer":
        if kw.get("drop"):
            result = close(store, target_id=kw["id"], kind="dropped",
                           why=kw.get("why"), changeset_id=cs)
        else:
            result = close(store, target_id=kw["id"], kind="answered",
                           event_id=kw.get("from"), changeset_id=cs)
    elif name == "merge_entities":
        result = merge_entities(store, merged_away=ref("a"), kept=ref("b"),
                                from_event=kw.get("from"), why=kw.get("why"),
                                changeset_id=cs)
    elif name == "unmerge":
        result = unmerge(store, same_as_id=kw["id"], why=kw.get("why"),
                         changeset_id=cs)
    elif name == "not_same":
        result = not_same(store, a=ref("a"), b=ref("b"), why=kw.get("why"),
                          changeset_id=cs)
    elif name == "watch_add":
        members = [i if store.get("entities", i) else resolve_ref(store, schema, i)
                   for i in (kw.get("ids") or [])]
        watch_add(store, kw["name"], type_name=kw.get("type"), where=kw.get("where"),
                  ids=members, props=kw.get("props"))
        return OpResult("watch_add", kw["name"], "watchlist")
    elif name == "coverage":
        from .scopes import add_coverage
        result = add_coverage(store, schema, scope=kw["scope"], count=int(kw["count"]),
                              from_event=kw["from"], qualifier=kw.get("qualifier"),
                              as_of=kw.get("as_of"), changeset_id=cs)
    elif name == "watch_rm":
        found = watch_rm(store, kw["name"])
        if not found:
            raise OpsError(f"no watchlist called {kw['name']!r}")
        return OpResult("watch_rm", kw["name"], "watchlist")
    else:                                            # pragma: no cover - OPS guards
        raise OpsError(f"unhandled op {name!r}")

    return OpResult(name, result.id, result.kind, result.reused, result.warnings)


# ------------------------------------------------------------- the batch


def run_ops(store: Store, schema: Schema, ops: list[dict[str, Any]], *,
            changeset_id: str | None = None,
            refs: dict[str, str] | None = None) -> OpsResult:
    """Apply a batch. All of it lands, or none of it does (D31).

    `refs` seeds the names: an importer that found the entity already there
    binds `$site` to it, and the rest of the batch needs no rewriting.
    """
    if not isinstance(ops, list):
        raise OpsError("an ops batch is a list of operations")
    if not ops:
        raise OpsError("empty ops batch")

    cs = changeset_id or store.open_changeset()
    refs = dict(refs or {})
    results: list[OpResult] = []
    with store.batch():
        for index, raw in enumerate(ops, start=1):
            if not isinstance(raw, dict):
                raise OpsError(f"op {index} is not an object: {raw!r}")
            where = f"op {index} ({raw.get('op', '?')})"
            op = _resolve_refs(raw, refs, where)
            try:
                result = apply_op(store, schema, op, changeset_id=cs)
            except (WriteError, SourceError, ValueError, KeyError) as exc:
                detail = f"missing argument {exc}" if isinstance(exc, KeyError) else exc
                raise OpsError(f"{where}: {detail}", exc, index) from exc
            results.append(result)

            bind = raw.get("as")
            if bind:
                if not REF.fullmatch(str(bind).strip()):
                    raise OpsError(
                        f'{where}: "as" must be a name like "$site", not {bind!r}')
                if result.id is None:                # pragma: no cover - all ops return one
                    raise OpsError(f"{where}: this op creates nothing to name")
                refs[str(bind).strip()] = result.id

    return OpsResult(results, refs, cs)


def load_ops(path: str | Path) -> list[dict[str, Any]]:
    """Read a batch from a JSON file: either a bare list or {"ops": [...]}."""
    import json
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict):
        data = data.get("ops")
    if not isinstance(data, list):
        raise OpsError(f"{path}: expected a list of ops, or an object with an "
                       f'"ops" list')
    return data
