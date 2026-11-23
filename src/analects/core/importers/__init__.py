"""Importers: a dataset in, an ops batch per record out (D22).

An importer is a pack of code, not an engine feature. It knows one dataset's
shape and nothing about storage: it reads the source text and yields `Record`s,
each carrying the words it is entitled to quote and the ops those words support.
Everything after that — evidence, resolution, staging, review — is the same
machinery a hand-written session uses. An importer can therefore never write
anything a person could not have written by hand.

Three rules the driver enforces for every importer:

1. **One event per record, not per value** (D25a). A record is whatever the
   source treats as one row of truth: a CSV row, an API object. All the claims
   that row supports cite that one event, so 500 rows make 500 events, not 3,000.

2. **An import never creates a duplicate.** Before a record's entity is created,
   the resolver runs. An exact match is used instead of a new entity — an import
   of data we already hold updates it. Anything weaker than exact is deferred for
   a person to look at; an importer is never allowed to decide a close call
   (D22, hard rule 4).

3. **A record is atomic.** One bad row is skipped with its reason, and the rest
   of the import continues (D31).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Protocol

from ...packs.loader import Schema
from ..notes import DEFER_REASONS, open_deferred
from ..ops import OpsError, run_ops
from ..relations import entity_label
from ..resolve import find
from ..store import Store
from ..writes import AmbiguousEntity, WriteError, merge


#: How many supporting entities one record may leave for a person before we
#: stop and say the record itself is the problem.
MAX_SET_ASIDE = 5


class ImportFailed(Exception):
    """The dataset could not be read at all. Per-record problems are reported."""


@dataclass
class Dataset:
    """A source document as the importer read it, ready to be snapshotted.

    `text` is what every quote is checked against, so it must be the source
    itself. Machine-readable sources are snapshotted in a canonical text form —
    CSV as published, JSON pretty-printed — and a record quotes itself in that
    same form (D31c).
    """

    text: str
    url: str
    source_type: str
    publisher: str | None = None
    published_at: str | None = None
    #: The rows a web reader read, and what else its records need to know of
    #: the reading (D63): kept on the dataset, not bolted on to it.
    rows: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)


@dataclass
class Record:
    """One record: what it is, the words it is quoting, and the ops they support.

    `ops` cite the record's event as `$event`; the driver adds the event op.

    `provides` and `needs` name the entity a record creates and the entity a
    record writes about. When the record that would have created a site is
    deferred, the fifty dated observations of that site are not fifty failures —
    they are one decision still outstanding, and are reported that way (D31g).
    """

    subject: str
    locator: str
    quote: str
    ops: list[dict[str, Any]] = field(default_factory=list)
    provides: str | None = None
    needs: str | None = None
    subject_ref: str | None = None        # the `as` name of the entity this is about
    #: Why this record is in the source and is deliberately not written. The
    #: count is reported like any other outcome: a source that holds rows we
    #: will not store must say so out loud, or a reader cannot tell a filter
    #: from an empty result (D38).
    skip: str | None = None
    #: `{ref: provides-key}` — an entity an earlier record in this same import
    #: created, bound here under a local ref. Records are separate batches, so a
    #: `$ref` does not survive between them; a division's eighty voters each
    #: cite their own line but all point at the one division (D35c).
    uses: dict[str, str] = field(default_factory=dict)
    #: `{ref: what to say}` for entities this record may only ever look up.
    #: A Commons division names the member who voted by id and nothing else; we
    #: can recognise that member, but we cannot honestly invent them from a
    #: record that never says who they are, so the record waits instead (D35b).
    requires_existing: dict[str, str] = field(default_factory=dict)


class Importer(Protocol):
    name: str
    description: str

    def load(self, path: str | None) -> Dataset: ...

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]: ...


def report_line(d: dict[str, Any]) -> str | None:
    """One line of what an importer reports when it finishes: who is behind each
    company (D61), who represents each site and how they voted (D62), and what
    could not be read. The CLI and the golden sessions print the same line."""
    if "chain" in d:
        return f"  behind {d['company']}: {d['chain']}"
    if "agreed" in d:
        return f"  agreed to the register's disclaimer: {d['agreed']}"
    if "search" in d:
        if "why" in d:
            return f"  search: {d['names']} not recorded ({d['why']})"
        said = ", ".join(f"{d[k]} {k}" for k in ("matched", "excluded", "open", "seen before")
                         if d.get(k))
        portals = ", ".join(f"{k} {v}" for k, v in sorted(
            (d.get("portals") or {}).items(), key=lambda kv: (-kv[1], kv[0])))
        return (f"  search into {d['search']}: {d['names']} application(s) — {said}"
                + (f"; on {portals}" if portals else ""))
    if "sibling" in d:
        return (f"  sibling: {d['sibling']}, controlled by {d['controlled_by']} "
                "(kept as a lead: no site known)")
    if "unmatched" in d:
        return f"  no register match: {d['unmatched']} ({d['why']}; kept as a lead)"
    if "unread" in d:
        return f"  not read: {d['unread']}"
    if "division" in d:
        return f"  division {d['division']}: {d['votes']} votes cast"
    if "questions and motions" in d:
        return f"  {d['questions and motions']} questions and motions matched"
    if "site" in d:
        seats = [d[k] for k in ("council_ward", "holyrood_constituency", "holyrood_region",
                                "westminster_constituency")
                 if d.get(k)]
        return (f"  {d['site']}: {', '.join(seats)}"
                + (f"; no member held for {d['no member held for']}"
                   if d.get("no member held for") else ""))
    if "unplaced" in d:
        return f"  not placed: {d['unplaced']} ({d['why']})"
    if "by-elections" in d:
        return f"  by-elections: {d['by-elections']} ({d['check']})"
    if "missing" in d:
        return f"  no councillors read for {d['missing']} ({d['why']})"
    if "refused" in d:
        return f"  refused: {d['refused']}"
    if "unheld" in d:
        return f"  not linked: {d['unheld']}"
    if "namesake" in d:
        return (f"  set aside: {d['namesake']} is named like {d['held']}, already held "
                "(one person, or two? kept as a question)")
    return None


# ------------------------------------------------------------- the registry


def importers() -> dict[str, Importer]:
    from . import (areas, committee_votes, companies_house, companies_house_api,
                   councillors, epoch, hansard, holyrood, interests, neso, parliament,
                   planning, votes)
    return {imp.name: imp for imp in (epoch.IMPORTER, parliament.IMPORTER,
                                      interests.IMPORTER, votes.IMPORTER,
                                      neso.IMPORTER, hansard.IMPORTER,
                                      companies_house.IMPORTER,
                                      planning.IMPORTER,
                                      companies_house_api.IMPORTER,
                                      holyrood.IMPORTER, areas.IMPORTER,
                                      councillors.IMPORTER, committee_votes.IMPORTER)}


#: An importer under the name it had before it read more (D64): the planning
#: importer read only Scotland until slice 38.
ALIASES = {"scottish-planning": "planning"}


def get_importer(name: str) -> Importer:
    known = importers()
    name = ALIASES.get(name, name)
    if name not in known:
        raise ImportFailed(f"no importer called {name!r}. Known: "
                           f"{', '.join(sorted(known))}")
    return known[name]


# ------------------------------------------------------------- the outcome


@dataclass
class RecordOutcome:
    subject: str
    locator: str
    outcome: str                  # created | updated | unchanged | deferred | skipped
    detail: str | None = None
    entity_id: str | None = None
    warnings: list[str] = field(default_factory=list)

    def json(self) -> dict[str, Any]:
        out = {"subject": self.subject, "locator": self.locator,
               "outcome": self.outcome}
        if self.detail:
            out["detail"] = self.detail
        if self.entity_id:
            out["entity"] = self.entity_id
        if self.warnings:
            out["warnings"] = self.warnings
        return out


@dataclass
class ImportResult:
    importer: str
    url: str
    changeset_id: str
    records: list[RecordOutcome]
    merged: dict[str, int] = field(default_factory=dict)
    staged: bool = False              # left for review rather than merged
    would_hold: dict[str, int] = field(default_factory=dict)
    derived: list[dict[str, Any]] = field(default_factory=list)
    reused: int = 0                   # pages not read again: read recently (D58)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.records:
            out[r.outcome] = out.get(r.outcome, 0) + 1
        return out

    def warnings(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.records:
            for w in r.warnings:
                out[w] = out.get(w, 0) + 1
        return out

    def json(self) -> dict[str, Any]:
        return {"importer": self.importer, "source": self.url,
                "changeset": self.changeset_id, "counts": self.counts(),
                "warnings": self.warnings(), "merged": self.merged,
                "staged": self.staged, "would_hold": self.would_hold,
                **({"derived": self.derived} if self.derived else {}),
                **({"reused": self.reused} if self.reused else {}),
                "records": [r.json() for r in self.records]}


# ---------------------------------------------------------------- resolution


def _label_for(store: Store, schema: Schema, target: str,
               bound: dict[str, str]) -> str:
    """The name the resolver should compare an edge target against."""
    entity_id = bound.get(target, target)
    if store.get("entities", entity_id):
        return entity_label(store, entity_id, schema)
    return target.lstrip("$")


def _as_updates(store: Store, schema: Schema, op: dict[str, Any],
                entity_id: str) -> list[dict[str, Any]]:
    """The same information, aimed at an entity that already exists.

    The fields become claims and the edges become relations, all citing the same
    event. Values we already hold from this exact event are reused rather than
    stored twice (D31d), so importing the same file again changes nothing.

    A name is handled specially (D31j). The resolver has just told us this entity
    is already known by some other name, so a name we matched it by is an alias,
    not a rival for its primary name.
    """
    spec = schema.entity(op["type"])
    name_fields = list(spec.identity.name_fields)
    known = _known_names(store, entity_id, name_fields)
    alias_field = next((f for f in name_fields[1:] if f in spec.properties), None)

    out: list[dict[str, Any]] = []
    for prop, raw in (op.get("fields") or {}).items():
        if prop in name_fields:
            if str(raw).strip().casefold() in known:
                continue                 # already on record, under some name
            if alias_field and prop == name_fields[0]:
                prop = alias_field
        out.append({"op": "claim", "entity": entity_id, "property": prop,
                    "value": raw, "from": op["from"]})
    for edge, target in (op.get("edges") or {}).items():
        out.append({"op": "relation", "subject": entity_id, "edge": edge,
                    "object": target, "from": op["from"]})
    return out


def _known_names(store: Store, entity_id: str, name_fields: list[str]) -> set[str]:
    """Every name this entity already answers to, however it is filed."""
    from ..identity import members
    ids = members(store, entity_id)
    if not (ids and name_fields):
        return set()
    marks_e = ",".join("?" for _ in ids)
    marks_f = ",".join("?" for _ in name_fields)
    rows = store.query(
        f"SELECT value FROM claims WHERE entity_id IN ({marks_e}) "
        f"AND property IN ({marks_f}) AND status!='rejected' AND retracted=0",
        (*ids, *name_fields))
    import json
    return {str(json.loads(r.value).get("value", "")).strip().casefold()
            for r in rows}


def _named(op: dict[str, Any]) -> str:
    fields = op.get("fields") or {}
    return fields.get("name") or fields.get("title") or op.get("as", "?")


def describe(name: str, type_name: str, candidates: list) -> str:
    return (f"{name!r} ({type_name}) may already be "
            + "; ".join(f"{c.name!r} ({c.entity_id}, {c.status} on {c.layer})"
                        for c in candidates))


def drop_ref(ops: list[dict[str, Any]], ref: str) -> list[dict[str, Any]]:
    """Remove the op that would create `ref`, and everything pointing at it."""
    out = []
    for op in ops:
        if op.get("as") == ref:
            continue
        if op.get("object") == ref or op.get("subject") == ref:
            continue
        edges = {k: v for k, v in (op.get("edges") or {}).items() if v != ref}
        if op.get("edges") and len(edges) != len(op["edges"]):
            op = {**op, "edges": edges}
        out.append(op)
    return out


def _kept_apart(op: dict[str, Any], name: str, distinct: list[str]) -> list[dict[str, Any]]:
    """The decisions a `distinct_from` stands for, recorded with the creation."""
    return [{"op": "not_same", "a": op.get("as"), "b": other,
             "why": f"listed as separate on import: {name!r}"} for other in distinct]


def plan_record(store: Store, schema: Schema, ops: list[dict[str, Any]], *,
                subject_ref: str | None = None, accept_new: bool = False,
                requires_existing: dict[str, str] | None = None
                ) -> tuple[list[dict[str, Any]], dict[str, str], list[str],
                           list[str], list[str], bool]:
    """Rewrite a record's ops against what the graph already holds.

    Returns the ops to run, the names already bound to entities that exist, the
    reason the record's own subject is a close call (if it is), the close calls
    about everything else, and the questions a person has already answered.

    A close call is never decided here. If the record's subject is ambiguous the
    whole record is deferred — there is nothing to write it against. If a
    supporting entity is ambiguous, only that entity is left out and noted: a
    site whose owner might be one of two companies is still a site, and holding
    back everything known about it would lose far more than it protects (D31g).
    """
    planned: list[dict[str, Any]] = []
    bound: dict[str, str] = {}
    blocked_subject: list[str] = []
    blocked_others: list[str] = []
    absent = False
    dropped: list[str] = []
    answered: list[str] = []

    for op in ops:
        if op.get("op") != "entity":
            planned.append(op)
            continue
        # entities a person has already ruled this is not: a councillor listed
        # as separate from an MSP of the same name (D62). They are passed over,
        # named as rejected on the creation, and recorded as not the same
        distinct = [str(i) for i in op.get("distinct_from") or ()]
        op = {k: v for k, v in op.items() if k != "distinct_from"}
        spec = schema.entity(op["type"])
        fields = op.get("fields") or {}
        name = next((fields[f] for f in spec.identity.name_fields if fields.get(f)), "")
        query = dict(fields)
        for edge, target in (op.get("edges") or {}).items():
            query[edge] = _label_for(store, schema, target, bound)

        result = find(store, schema, name, op["type"], fields=query)
        if distinct:
            result.candidates = [c for c in result.candidates if c.entity_id not in distinct]
        exact = [c for c in result.candidates if c.status == "match"]
        lookup_only = (requires_existing or {}).get(op.get("as", ""))
        if distinct and not exact and not result.strong and not lookup_only:
            planned.append({**op, "rejected_candidates": ",".join(distinct)})
            planned += _kept_apart(op, name, distinct)
            continue
        if len(exact) == 1:
            bound[op.get("as", "")] = exact[0].entity_id
            planned.extend(_as_updates(store, schema, op, exact[0].entity_id))
        elif lookup_only:
            # This record is not entitled to create this entity, so both a miss
            # and an ambiguity make it wait (D35b) — but they are not the same
            # question, and the deferral says which one it is.
            absent = not result.strong
            blocked_subject.append(lookup_only if absent else
                                   f"{lookup_only}; closest: "
                                   + describe(name, op["type"], result.strong))
        elif result.strong:
            reason = describe(name, op["type"], result.strong)
            if subject_ref is None or op.get("as") == subject_ref:
                if accept_new:
                    # A person has looked and says it is its own entity. The
                    # rejection goes on the creation, and the answer is recorded
                    # as a decision — otherwise `analects dupes` would go on proposing
                    # the pair a person has already ruled on (D31g). Those listed
                    # as separate were ruled on too, and are recorded with them
                    planned.append({**op, "rejected_candidates": ",".join(
                        [c.entity_id for c in result.strong] + distinct)})
                    for candidate in result.strong:
                        planned.append({
                            "op": "not_same", "a": op.get("as"),
                            "b": candidate.entity_id,
                            "why": f"confirmed on import: {name!r} is not "
                                   f"{candidate.name!r}"})
                    planned += _kept_apart(op, name, distinct)
                    answered.append(reason)
                    continue
                blocked_subject.append(reason)
                planned.append(op)
            else:
                blocked_others.append(reason)
                dropped.append(op.get("as", ""))
                planned.append(op)
        else:
            planned.append(op)

    # dropped at the end, so ops added after the one we are dropping — the
    # relations that point at it — go with it
    for ref in dropped:
        planned = drop_ref(planned, ref)
    bound.pop("", None)
    return planned, bound, blocked_subject, blocked_others, answered, absent


# ------------------------------------------------------------------ the run


def run_import(store: Store, schema: Schema, name: str, path: str | None = None, *,
               limit: int | None = None, merge_after: bool = True,
               dry_run: bool = False, published_at: str | None = None,
               accept_new: list[str] | None = None,
               on_record: Callable[[RecordOutcome], None] | None = None,
               actor: str | None = None, surface: str | None = None,
               refresh: bool = False) -> ImportResult:
    """Import a dataset.

    `accept_new` names subjects a person has already looked at and confirmed are
    their own entities — the answer to a deferral from an earlier run. Anything
    not named there is still deferred rather than guessed.
    """
    importer = get_importer(name)
    # an importer that reads other people's servers remembers what it read, in
    # this graph, so a second run does not read it all again (D58)
    loaded = (importer.load(path, store=store, refresh=refresh)   # type: ignore[call-arg]
              if getattr(importer, "reads_the_web", False) else importer.load(path))
    # most importers read one document; one that follows a record across
    # several pages (a planning application's tabs) gives one per page, and
    # each page is its own source (D57)
    datasets = loaded if isinstance(loaded, list) else [loaded]
    for data in datasets:
        if published_at:
            data.published_at = published_at
        if data.source_type not in schema.source_types:
            raise ImportFailed(f"{name}: unknown source type {data.source_type!r}")

    # An import is its own piece of work, never folded into whatever the person
    # happened to have staged (D47b). Until slice 21 this label was dropped
    # whenever another changeset was already open.
    changeset_id = store.new_changeset(label=f"import {name}")
    outcomes: list[RecordOutcome] = []
    unavailable: dict[str, str] = {}

    made: dict[str, str] = {}                 # provides-key -> the entity it made
    for data, record in ((d, r) for d in datasets for r in importer.records(d, limit)):
        if record.skip:
            outcome = RecordOutcome(record.subject, record.locator, "skipped",
                                    record.skip)
        elif record.needs and record.needs in unavailable:
            outcome = RecordOutcome(record.subject, record.locator, "skipped",
                                    f"{record.needs} was not imported "
                                    f"({unavailable[record.needs]})")
        else:
            outcome = _one_record(store, schema, data, record, changeset_id, dry_run,
                                  accept_new=set(accept_new or ()),
                                  uses={ref: made[key] for ref, key
                                        in record.uses.items() if key in made})
            if record.provides and outcome.outcome in ("deferred", "skipped"):
                unavailable[record.provides] = outcome.outcome
            elif record.provides and outcome.entity_id:
                made[record.provides] = outcome.entity_id
        outcomes.append(outcome)
        if on_record:
            on_record(outcome)

    # what follows from the records as a whole — a site placed at its first
    # application's point — is derived last, in the same changeset (D58)
    derived = (importer.finish(store, schema, changeset_id)          # type: ignore[attr-defined]
               if hasattr(importer, "finish") and not dry_run else [])
    url = datasets[0].url if len(datasets) == 1 else f"{len(datasets)} pages"
    result = ImportResult(name, url, changeset_id, outcomes,
                          staged=not merge_after and not dry_run,
                          derived=derived or [],
                          reused=getattr(importer, "reused", 0) or 0)
    if hasattr(importer, "reused"):
        importer.reused = 0
    if merge_after and not dry_run:
        # D22: an import changeset merges itself — the person asked for the whole
        # dataset, so being asked about each row of it is not review, it is
        # attrition. What a stricter policy WOULD have held is still counted and
        # reported, so the noise is visible without being in the way (D33e).
        from ..policy import decide, held_reasons
        result.would_hold = held_reasons(
            decide(store, schema, store.staged(changeset_id)))
        result.merged = merge(store, changeset_id=changeset_id, policy="auto",
                              actor=actor, surface=surface,
                              why=f"import {name}")
    store.close_if_unused(changeset_id)
    return result


def _one_record(store: Store, schema: Schema, data: Dataset, record: Record,
                changeset_id: str, dry_run: bool,
                accept_new: set[str] = frozenset(),
                uses: dict[str, str] | None = None) -> RecordOutcome:
    event_op = {"op": "event", "as": "$event", "source": data.url,
                "type": data.source_type, "locator": record.locator,
                "quote": record.quote, "text": data.text,
                "publisher": data.publisher, "published_at": data.published_at}
    try:
        planned, bound, subject_blocked, set_aside, answered, absent = plan_record(
            store, schema, record.ops, subject_ref=record.subject_ref,
            requires_existing=record.requires_existing,
            accept_new=record.subject in accept_new
            or (record.provides or "") in accept_new)
    except (WriteError, ValueError) as exc:
        return RecordOutcome(record.subject, record.locator, "skipped", str(exc))

    bound.update(uses or {})
    if subject_blocked:
        if dry_run:
            return RecordOutcome(record.subject, record.locator, "deferred",
                                 "; ".join(subject_blocked))
        return _defer(store, schema, data, record, changeset_id,
                      "; ".join(subject_blocked), ambiguous=not absent)

    if dry_run:
        made = ("created" if any(op.get("op") == "entity" for op in planned)
                else "updated")
        return RecordOutcome(record.subject, record.locator, made,
                             f"{len(planned)} ops")

    unresolved: list[tuple[str, str]] = []
    # An entity the batch is about to create may turn out to look like another
    # entity the same batch just created — Epoch naming an owner "Google" and a
    # user "Google DeepMind". The resolver cannot see that until the first one
    # exists, so it surfaces here. Leave that one out, note it, and keep going.
    for _ in range(MAX_SET_ASIDE):
        try:
            result = run_ops(store, schema, [event_op] + planned,
                             changeset_id=changeset_id, refs=dict(bound))
            break
        except OpsError as exc:
            cause, index = exc.cause, exc.index
            if not (isinstance(cause, AmbiguousEntity) and index):
                return RecordOutcome(record.subject, record.locator, "skipped",
                                     str(exc))
            failed = ([event_op] + planned)[index - 1]
            ref = failed.get("as")
            if not ref or ref == record.subject_ref:
                return _defer(store, schema, data, record, changeset_id, str(cause))
            unresolved.append((_named(failed), failed.get("type", "?")))
            planned = drop_ref(planned, ref)
    else:                                            # pragma: no cover - bounded
        return RecordOutcome(record.subject, record.locator, "skipped",
                             f"still ambiguous after {MAX_SET_ASIDE} attempts")

    for name, type_name in unresolved:
        # described now, against what survived the batch: the ids seen inside a
        # rolled-back attempt no longer exist (D31g)
        again = find(store, schema, name, type_name)
        if again.strong:
            set_aside.append(describe(name, type_name, again.strong))
    for question in set_aside:
        _defer(store, schema, data, record, changeset_id, question)
    for question in answered:
        _close_question(store, schema, changeset_id, question)

    # the entity a record is about is its subject when it names one; a record
    # that also makes the site it belongs to is still about its permit (D57)
    entity_id = None
    if record.subject_ref:
        key = record.subject_ref.lstrip("$")
        entity_id = (result.refs.get(key) or result.refs.get(record.subject_ref)
                     or bound.get(record.subject_ref) or bound.get(key))
    if entity_id is None:
        entity_id = next((r.id for r in result.results if r.op == "entity"), None)
    if entity_id is None and bound:
        entity_id = next(iter(bound.values()))
    fresh = [r for r in result.results if not r.reused]
    outcome = "created" if any(r.op == "entity" for r in result.results) else (
        "unchanged" if not fresh else "updated")
    detail = ("set aside for you: " + "; ".join(set_aside)) if set_aside else None
    return RecordOutcome(record.subject, record.locator, outcome, detail,
                         entity_id=entity_id, warnings=result.warnings)


def _close_question(store: Store, schema: Schema, changeset_id: str,
                    question: str) -> None:
    """A question a person has now answered is closed, not left open forever."""
    from ..notes import close
    wanted = _question_text(question)
    for row in open_deferred(store):
        if row.text == wanted:
            try:
                with store.batch():
                    close(store, target_id=row.id, kind="dropped",
                          why="answered on import: confirmed as separate entities",
                          changeset_id=changeset_id)
            except WriteError:                       # pragma: no cover - already closed
                pass


def _question_text(why: str) -> str:
    return (f"{why}. If they are the same, add the other name as an alias of "
            f"the entity we hold; if not, create it with --rejected-candidates. "
            f"Then import again.")


def _defer(store: Store, schema: Schema, data: Dataset, record: Record,
           changeset_id: str, why: str, *, ambiguous: bool = True) -> RecordOutcome:
    """Park a question for a person, with the resolver's own reasoning attached.

    The text is the question and nothing else — deliberately not the row that
    raised it. Twenty rows naming the same two companies are one question, and
    which row happens to reach it first changes between runs (D31g).

    `ambiguous=False` is the other kind: not "which of these two is it" but
    "this one is not here at all". The standing advice about aliases and
    `--rejected-candidates` is about telling two entities apart, and appending
    it where there is no second entity sends the reader looking for one. Found
    by the slice-8 sweep.
    """
    try:
        with store.batch():
            run_ops(store, schema, [{
                "op": "defer",
                "reason": "ambiguous_entity" if ambiguous else "missing_entity",
                "source": data.url,
                "text": _question_text(why) if ambiguous else why,
            }], changeset_id=changeset_id)
    except OpsError as exc:                          # pragma: no cover - defer is simple
        return RecordOutcome(record.subject, record.locator, "skipped", str(exc))
    return RecordOutcome(record.subject, record.locator, "deferred", why)


def render_import(result: ImportResult, *, verbose: bool = False) -> str:
    counts = result.counts()
    lines = [f"import {result.importer}: {result.url}",
             "  " + ("  ".join(f"{k} {v}" for k, v in counts.items()) or "nothing")]
    if result.staged:
        lines.append(f"  staged in {result.changeset_id} — review it, then "
                     f"`analects merge --changeset {result.changeset_id}`")
    elif result.merged:
        lines.append("  merged: " + ", ".join(f"{k} {v}"
                                              for k, v in result.merged.items()))
    if result.reused:
        lines.append(f"  {result.reused} page(s) read recently were not read again "
                     "(--refresh reads them)")
    located = [d for d in result.derived if "coordinates" in d]
    placed = [d for d in result.derived if d.get("property") == "region"]
    if located:
        lines.append(f"  placed {len(located)} site(s) on the map, derived from "
                     "their earliest application's point or their grid reference")
    if placed:
        lines.append(f"  placed {len(placed)} site(s) in their nation, derived from "
                     "the council their pages name (the pack's place list)")
    # who is behind each company, and what the register did not settle (D61)
    lines += [line for line in map(report_line, result.derived) if line]
    warnings = result.warnings()
    if warnings:
        lines.append("  warnings:")
        for text, n in sorted(warnings.items(), key=lambda kv: -kv[1]):
            lines.append(f"    {n:>4} x {text}")
    if result.would_hold:
        lines.append("  merged without review (an import is one decision). "
                     "Your policy would otherwise have asked about:")
        for text, n in sorted(result.would_hold.items(), key=lambda kv: -kv[1]):
            lines.append(f"    {n:>4} x {text}")
    for label, outcome in (("deferred for you to decide", "deferred"),
                           ("skipped", "skipped")):
        rows = [r for r in result.records if r.outcome == outcome]
        if not rows:
            continue
        lines.append(f"  {label}:")
        # fifty observations of one site held back for one reason are one line
        by_reason: dict[str, list[str]] = {}
        for r in rows:
            by_reason.setdefault(r.detail or "", []).append(r.subject)
        for reason, subjects in list(by_reason.items())[:20]:
            if len(subjects) == 1:
                lines.append(f"    {subjects[0]}: {reason}")
            else:
                lines.append(f"    {len(subjects)} records ({subjects[0]} … "
                             f"{subjects[-1]}): {reason}")
        if len(by_reason) > 20:
            lines.append(f"    ... and {len(by_reason) - 20} more")
    if verbose:
        lines.append("  records:")
        for r in result.records:
            lines.append(f"    {r.outcome:<10} {r.locator:<34} {r.subject}")
    return "\n".join(lines)


__all__ = ["Dataset", "ImportFailed", "ImportResult", "Importer", "Record",
           "RecordOutcome", "DEFER_REASONS", "get_importer", "importers",
           "plan_record", "render_import", "run_import"]
