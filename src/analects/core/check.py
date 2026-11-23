"""`analects check`: a document in, triaged ops out — and nothing written (D16, D34).

The agent has read the document and says what it thinks the document says, as a
list of **mentions**. This module does the parts that must not be improvised:

    the quote           is it really in the document? (hard rule 6, before all else)
    the entity          which one is this, if any — the resolver decides, not the
                        prose around the name
    the value           does it parse under that property's type and unit
    the difference      is this new, does it disagree with what we hold, or does
                        it only repeat something we already have
    the ops             a batch ready for `analects write --ops`, with `$ref` linking
                        each claim to the event that supports it

Every step is deterministic: no model, no API key, no randomness, so the same
document and the same mentions give the same answer from Claude Code, from
claude.ai, and from a test.

`check` never writes. It cannot: a mention that would create an entity comes back
as an op for a person to look at, never as a row. What it refuses, it refuses by
leaving the op out and saying why.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from ..packs.loader import PackError, Schema
from .config import Config, load_config
from .resolve import find
from .sources import normalise_text, quote_locates, verify_quote
from .store import Store
from .values import ValueError_, parse_value, render_value

#: What a mention may say. Anything else is a mistake worth naming.
MENTION_FIELDS = {
    "entity_text", "type", "property", "edge", "value", "quote", "locator",
    "kind", "valid_from", "valid_to", "period", "on", "retract", "low", "high",
    "method", "inputs", "attributes", "note",
}

#: The verdicts, worst first. A person reads them in this order.
VERDICTS = ("refused", "unmatchable", "new", "stale", "missing", "alongside",
            "corroborates", "unchanged")


class CheckError(Exception):
    """The request itself is malformed — not one mention, but the whole call."""


@dataclass
class Mention:
    raw: dict[str, Any]

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    @property
    def entity_text(self) -> str:
        return str(self.raw.get("entity_text") or "").strip()

    @property
    def field(self) -> str:
        return str(self.raw.get("property") or self.raw.get("edge") or "")

    @property
    def is_edge(self) -> bool:
        return bool(self.raw.get("edge"))

    def describe(self) -> str:
        return f"{self.entity_text or '?'} {self.field}={self.raw.get('value')}"


@dataclass
class Triaged:
    mention: Mention
    verdict: str
    detail: str
    entity_id: str | None = None
    candidates: list[Any] = field(default_factory=list)
    ops: list[dict[str, Any]] = field(default_factory=list)

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verdict": self.verdict, "detail": self.detail,
                               "mention": self.mention.raw}
        if self.entity_id:
            out["entity"] = self.entity_id
        if self.candidates:
            out["candidates"] = [c.json() for c in self.candidates]
        return out


@dataclass
class CheckResult:
    url: str
    source_type: str
    items: list[Triaged]
    ops: list[dict[str, Any]]
    text_sha: str

    def by_verdict(self) -> dict[str, list[Triaged]]:
        out: dict[str, list[Triaged]] = {}
        for item in self.items:
            out.setdefault(item.verdict, []).append(item)
        return {v: out[v] for v in VERDICTS if v in out}

    def counts(self) -> dict[str, int]:
        return {v: len(items) for v, items in self.by_verdict().items()}

    def json(self) -> dict[str, Any]:
        return {"source": self.url, "type": self.source_type,
                "text_sha": self.text_sha, "counts": self.counts(),
                "items": [i.json() for i in self.items], "ops": self.ops}


# ---------------------------------------------------------------- the check


def check(store: Store, schema: Schema, *, text: str, url: str, source_type: str,
          mentions: list[dict[str, Any]], locator_prefix: str = "",
          published_at: str | None = None, publisher: str | None = None,
          text_file: str | None = None, cfg: Config | None = None) -> CheckResult:
    cfg = cfg or load_config()
    if source_type not in schema.source_types:
        raise CheckError(f"unknown source type {source_type!r}. Use one of: "
                         f"{', '.join(schema.source_types)}")
    if not isinstance(mentions, list):
        raise CheckError("mentions must be a list, one object per fact")
    if not text.strip():
        raise CheckError("the document is empty; there is nothing to check against")

    state = _Session(store, schema, cfg, text, url, source_type,
                     published_at, publisher, text_file)
    items = [state.one(Mention(m if isinstance(m, dict) else {}), i)
             for i, m in enumerate(mentions, start=1)]
    return CheckResult(url, source_type, items, state.ops,
                       hashlib.sha256(text.encode()).hexdigest()[:16])


class _Session:
    """One document's worth of checking, holding the ops as they accumulate."""

    def __init__(self, store, schema, cfg, text, url, source_type,
                 published_at, publisher, text_file):
        self.store, self.schema, self.cfg = store, schema, cfg
        self.text, self.url, self.source_type = text, url, source_type
        self.published_at, self.publisher = published_at, publisher
        self.text_file = text_file
        self.ops: list[dict[str, Any]] = []
        self._events: dict[tuple[str, str], str] = {}     # (locator, quote) -> $ref
        self._entities: dict[tuple[str, str], str] = {}   # (type, text) -> $ref or id
        self._created: set[str] = set()                   # entity refs already emitted
        self._last_event: str = ""

    # ------------------------------------------------------------ one mention

    def one(self, mention: Mention, index: int) -> Triaged:
        where = f"mention {index}"
        unknown = set(mention.raw) - MENTION_FIELDS
        if unknown:
            return Triaged(mention, "refused",
                           f"{where}: unknown field(s) {', '.join(sorted(unknown))}. "
                           f"Known: {', '.join(sorted(MENTION_FIELDS))}")
        for required in ("entity_text", "quote", "locator"):
            if not str(mention.get(required) or "").strip():
                return Triaged(mention, "refused", f"{where}: no {required}")
        if not mention.field:
            return Triaged(mention, "refused",
                           f"{where}: say which property or edge this is about")
        if mention.raw.get("property") and mention.raw.get("edge"):
            return Triaged(mention, "refused",
                           f"{where}: give a property or an edge, not both")
        if str(mention.raw.get("property")).strip().casefold() == "edge":
            return Triaged(mention, "refused",
                           f"{where}: \"edge\" is not a property: give the relation as "
                           f"\"edge\": \"developer\" (or operator, owner, …)")

        # hard rule 6 first: a quote that is not there settles everything else
        quote = str(mention.get("quote"))
        if not verify_quote(quote, self.text):
            return Triaged(mention, "refused",
                           f"this quote is not in the document. Re-read it and copy "
                           f"the exact words, or drop the claim.")
        # ...and one that is everywhere in it settles just as much (D42). Checked
        # here as well as at write time, or `check` would hand back ops that the
        # write then refuses — found by the slice-15 sweep.
        locates, found = quote_locates(quote, self.text)
        if not locates:
            return Triaged(mention, "refused",
                           f"this quote appears {found} times in the document, so "
                           f"it does not say where the value came from. Quote the "
                           f"span that actually states it.")

        try:
            spec = self.schema.entity(str(mention.get("type") or ""))
        except PackError as exc:
            return Triaged(mention, "refused", f"{where}: {exc}")

        if not mention.is_edge and spec.prop(mention.field) is None \
                and mention.field in spec.edges:
            # `"property": "developer"`: the quote states a relation, so read it
            # as one rather than refuse it, and say so
            raw = {k: v for k, v in mention.raw.items() if k != "property"}
            triaged = self._edge(Mention({**raw, "edge": mention.field}), spec, quote, where)
            triaged.detail = (f"read as the {mention.field} relation"
                              + (f"; {triaged.detail}" if triaged.detail else ""))
            return triaged
        if mention.is_edge:
            return self._edge(mention, spec, quote, where)
        return self._property(mention, spec, quote, where)

    # ------------------------------------------------------------- properties

    def _property(self, mention: Mention, spec, quote: str, where: str) -> Triaged:
        prop = spec.prop(mention.field)
        if prop is None:
            known = ", ".join(sorted(spec.properties))
            return Triaged(mention, "refused",
                           f"{where}: {spec.name} has no property {mention.field!r}. "
                           f"Known: {known}")
        try:
            stored = parse_value(prop, mention.field, str(mention.get("value")),
                                 low=mention.get("low"), high=mention.get("high"))
        except ValueError_ as exc:
            return Triaged(mention, "refused", f"{where}: {exc}")

        found = self._resolve(mention, spec)
        if found.verdict is not None:
            return Triaged(mention, found.verdict, found.detail,
                           candidates=found.candidates)

        verdict, detail = self._diff(found.entity_id, mention.field, stored, mention)
        ops: list[dict[str, Any]] = []
        if verdict != "unchanged":
            # order matters: the event, then anything it creates, then the claim
            ops += self._event_op(mention, quote)
            ops += self._entity_op(found, mention)
            ops.append(self._claim_op(mention, found.entity_id or found.ref))
            self.ops.extend(ops)
        if found.is_new:
            verdict, detail = "new", found.detail
        return Triaged(mention, verdict, detail, found.entity_id, ops=ops)

    # ------------------------------------------------------------- relations

    def _edge(self, mention: Mention, spec, quote: str, where: str) -> Triaged:
        try:
            ref = self.schema.edge(spec.name, mention.field)
        except PackError as exc:
            return Triaged(mention, "refused", f"{where}: {exc}")

        subject = self._resolve(mention, spec)
        if subject.verdict is not None:
            return Triaged(mention, subject.verdict, subject.detail,
                           candidates=subject.candidates)

        target_type = ref.object_type if not ref.flipped else ref.subject_type
        other = self._resolve(mention, self.schema.entity(target_type),
                              text=str(mention.get("value") or ""))
        if other.verdict is not None:
            return Triaged(mention, other.verdict,
                           f"the {mention.field} — {other.detail}",
                           candidates=other.candidates)

        verdict, detail = self._diff(subject.entity_id, mention.field,
                                     {"value": other.entity_id or other.ref,
                                      "label": str(mention.get("value"))}, mention,
                                    is_edge=True)
        ops: list[dict[str, Any]] = []
        if verdict != "unchanged":
            ops += self._event_op(mention, quote)
            ops += self._entity_op(subject, mention)
            ops += self._entity_op(other, mention, name=str(mention.get("value")))
            ops.append({"op": "relation",
                    "subject": subject.entity_id or subject.ref,
                    "edge": mention.field,
                    "object": other.entity_id or other.ref,
                    "from": self._events[(str(mention.get("locator")), quote)],
                    **_time(mention),
                    **({"kind": mention.get("kind")} if mention.get("kind") else {}),
                    **({"attributes": mention.get("attributes")}
                       if mention.get("attributes") else {})})
            self.ops.extend(ops)
        if subject.is_new or other.is_new:
            verdict = "new"
            detail = subject.detail if subject.is_new else other.detail
        return Triaged(mention, verdict, detail, subject.entity_id, ops=ops)

    # ------------------------------------------------------------- resolution

    def _resolve(self, mention: Mention, spec, text: str | None = None) -> "_Found":
        name = text if text is not None else mention.entity_text
        key = (spec.name, name.casefold())
        if key in self._entities:
            bound = self._entities[key]
            # A new one bound earlier may not have been created yet: the
            # mention that bound it can have stopped short (an ambiguous edge)
            return _Found(entity_id=None if bound.startswith("$") else bound,
                          ref=bound, is_new=bound.startswith("$"),
                          new_spec=spec, new_name=name,
                          detail=f"{name!r} is created earlier in this batch"
                          if bound.startswith("$") else "")

        result = find(self.store, self.schema, name, spec.name, cfg=self.cfg)
        exact = [c for c in result.candidates if c.status == "match"]
        if len(exact) == 1:
            self._entities[key] = exact[0].entity_id
            return _Found(entity_id=exact[0].entity_id)
        if result.strong:
            listed = "; ".join(f"{c.name!r} ({c.entity_id}, {c.status} on {c.layer})"
                               for c in result.strong)
            return _Found(verdict="unmatchable",
                          detail=f"{name!r} may be {listed} — a person decides, "
                                 f"then run this again",
                          candidates=result.strong)
        # nothing matches: propose creating it, and say so
        ref = f"${_slug(name)}"
        while ref in self._entities.values():
            ref += "_"
        self._entities[key] = ref
        return _Found(ref=ref, is_new=True, new_spec=spec, new_name=name,
                      detail=f"no {spec.name} called {name!r} — the batch would "
                             f"create one")

    # ------------------------------------------------------------------- diff

    def _diff(self, entity_id: str | None, prop: str, stored: dict,
              mention: Mention, is_edge: bool = False) -> tuple[str, str]:
        if entity_id is None:
            return "missing", "a new entity holds nothing yet"
        from .claims import entity_state, relation_state
        entity = self.store.get("entities", entity_id)
        spec = self.schema.entity(entity.type)
        # Compare against what we hold FOR THE DATE THIS CLAIM IS ABOUT. A
        # mention of an MP's party in 2024 is not "missing" because she left
        # Parliament since; it is a statement about 2024, and 2024 is what it
        # has to be checked against (D34d).
        as_of = mention.get("valid_from") or mention.get("on")
        when = f" as of {as_of}" if as_of else ""
        if is_edge:
            edges, _ = relation_state(self.store, self.schema, entity_id,
                                      entity.type, self.cfg, as_of=as_of)
            st = edges.get(prop)
        else:
            st = entity_state(self.store, spec, entity_id, self.cfg,
                              as_of=as_of).get(prop)
        if st is not None and st.current is None and st.values:
            # a set: a value already in it is held; one that is not adds to it,
            # and contradicts nothing (D08, D66)
            now = (stored.get("label") or stored.get("value")) if is_edge \
                else render_value(stored)
            held = [render_value(x.stored) for x in st.values]
            if any(normalise_text(str(h)) == normalise_text(str(now)) for h in held):
                if self._already_stored(entity_id, prop):
                    return "unchanged", (f"{prop} already includes {now}{when}, from this "
                                         f"same publisher")
                return "corroborates", (f"{prop} already includes {now}{when}; a second "
                                        f"source helps")
            return "missing", f"we hold {prop} = {', '.join(held)}{when}; this adds one"
        if st is None or st.current is None:
            return "missing", f"we hold no {prop} for this entity{when}"

        was = render_value(st.current.stored)
        now = (stored.get("label") or stored.get("value")) if is_edge \
            else render_value(stored)
        if normalise_text(str(was)) == normalise_text(str(now)):
            if self._already_stored(entity_id, prop):
                return "unchanged", (f"{prop} is already {was}{when}, from this "
                                     f"same publisher")
            return "corroborates", (f"{prop} is already {was}{when}; a second "
                                    f"source helps")
        kind = mention.get("kind")
        if kind in ("projection", "rumoured"):
            # Neither can displace a stated value (D7), so this is not a
            # disagreement about what is true now — it sits beside it.
            return "alongside", (f"we hold {prop} = {was}{when}; a {kind} does "
                                 f"not displace it")
        return "stale", f"we hold {prop} = {was}{when}"

    def _already_stored(self, entity_id: str, prop: str) -> bool:
        """Is this value already on record from this PUBLISHER?

        Not from this line, and not even from this page. Independence is by
        domain (D6): two documents from parliament.uk are one source, so a
        second quote from the same publisher cannot raise confidence by a single
        point. Proposing it would be an op that changes nothing (D34c).
        """
        rows = self.store.query(
            "SELECT c.id FROM claims c JOIN events e ON e.id = c.event_id "
            "JOIN sources s ON s.id = e.source_id "
            "WHERE c.entity_id=? AND c.property=? AND c.status!='rejected' "
            "AND s.domain=?",
            (entity_id, prop, _domain(self.url)))
        return bool(rows)

    # -------------------------------------------------------------------- ops

    def _event_op(self, mention: Mention, quote: str) -> list[dict[str, Any]]:
        key = (str(mention.get("locator")), quote)
        if key in self._events:
            self._last_event = self._events[key]
            return []
        ref = f"$ev{len(self._events) + 1}"
        self._events[key] = ref
        self._last_event = ref
        op: dict[str, Any] = {
            "op": "event", "as": ref, "source": self.url, "type": self.source_type,
            "locator": key[0], "quote": quote,
        }
        if self.published_at:
            op["published_at"] = self.published_at
        if self.publisher:
            op["publisher"] = self.publisher
        # Only the first event carries the document: `add_event` snapshots it on
        # the source, and every later event for the same source reads it back.
        if len(self._events) == 1:
            if self.text_file:
                op["text_file"] = self.text_file
            else:
                op["text"] = self.text
        return [op]

    def _entity_op(self, found: "_Found", mention: Mention,
                   name: str | None = None) -> list[dict[str, Any]]:
        """The op that would create an entity nothing matched.

        Only the name: a document that mentions a site in passing is not a
        reason to invent the rest of it. Under the write policy the creation
        waits for a person anyway, and the pack will call it thin — which is the
        honest description of what the document actually supports (D34b).
        """
        if not found.is_new or found.ref in self._created:
            return []
        self._created.add(found.ref)
        spec = found.new_spec
        field_name = (spec.identity.name_fields or ["name"])[0]
        return [{"op": "entity", "as": found.ref, "type": spec.name,
                 "from": self._last_event, "rejected_candidates": "none",
                 "fields": {field_name: name or found.new_name}}]

    def _claim_op(self, mention: Mention, entity: str) -> dict[str, Any]:
        op: dict[str, Any] = {
            "op": "claim", "entity": entity, "property": mention.field,
            "value": mention.get("value"),
            "from": self._events[(str(mention.get("locator")), str(mention.get("quote")))],
            **_time(mention),
        }
        for key in ("kind", "low", "high", "method", "inputs", "period"):
            if mention.get(key) is not None:
                op[key] = mention.get(key)
        if mention.get("retract"):
            op["retract"] = True
        return op


@dataclass
class _Found:
    entity_id: str | None = None
    ref: str | None = None
    is_new: bool = False
    verdict: str | None = None
    detail: str = ""
    candidates: list[Any] = field(default_factory=list)
    new_spec: Any = None
    new_name: str = ""


def _time(mention: Mention) -> dict[str, Any]:
    return {k: mention.get(k) for k in ("valid_from", "valid_to", "on")
            if mention.get(k) is not None}


def _slug(name: str) -> str:
    out = "".join(c if c.isalnum() else "_" for c in name.strip().casefold())
    out = out.strip("_") or "entity"
    return out if out[0].isalpha() or out[0] == "_" else f"e_{out}"


def _domain(url: str) -> str:
    from .sources import domain_of
    return domain_of(url)


def load_mentions(path: str) -> list[dict[str, Any]]:
    import json
    from pathlib import Path
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict):
        data = data.get("mentions")
    if not isinstance(data, list):
        raise CheckError(f"{path}: expected a list of mentions, or an object with "
                         f'a "mentions" list')
    return data


# ------------------------------------------------------------------- render


VERDICT_HELP = {
    "refused": "not staged — the document does not support this",
    "unmatchable": "not staged — which entity this is needs a person",
    "new": "would create an entity; read it before staging",
    "stale": "disagrees with what we hold",
    "missing": "we hold nothing for this yet",
    "alongside": "a forecast or a rumour; it does not displace what we hold",
    "corroborates": "we hold this already; a second source raises confidence",
    "unchanged": "already on record from this publisher — no op",
}


def render_check(result: CheckResult) -> str:
    lines = [f"check {result.url}  [{result.source_type}]  "
             + "  ".join(f"{v} {n}" for v, n in result.counts().items())]
    for verdict, items in result.by_verdict().items():
        lines.append(f"\n{verdict} — {VERDICT_HELP[verdict]}")
        for item in items:
            lines.append(f"  {item.mention.describe()}")
            lines.append(f"      {item.detail}")
    if result.ops:
        lines.append(f"\n{len(result.ops)} op(s) ready. Read them, drop any you "
                     f"cannot stand behind, then `analects write --ops <file>`.")
    else:
        lines.append("\nnothing to stage.")
    return "\n".join(lines)
