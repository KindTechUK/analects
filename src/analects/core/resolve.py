"""The resolver: is this mention an entity we already have? (D11, D11b)

Three layers, tried in order; the fourth (embeddings) is slice 9.

    external_id   an id the query carries (or the query text itself) matches an id
                  an entity holds -> match
    alias         the names are equal once normalised: case and punctuation
                  folded, the pack's filler tokens dropped, and the values of the
                  pack's strip_fields (an operator prefix, a place suffix) removed
                  -> match, or `ambiguous` if several entities share the name
    fuzzy         within a block, name similarity (rapidfuzz token_set_ratio)
                  -> propose (>= propose_threshold), near_miss, or nothing. A
                  near miss whose context agrees on two or more fields (same
                  operator and same place) is promoted to propose.

Before any scoring, discriminators VETO: when both sides hold values for a
discriminating field and those values have never overlapped, it is not a match,
however alike the names. Blocks and vetoes use every value an entity has ever
held, so a site whose operator changed still blocks with its old operator, and
two members who both sat for Dover are still told apart by their given names.

A proposal is only a proposal: the human confirms it (hard rule 4). The resolver
never writes.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from ..packs.loader import EntitySpec, Schema
from .config import Config, load_config
from .identity import canonical, different
from .store import Store

STATUS_ORDER = {"match": 0, "ambiguous": 1, "propose": 2, "near_miss": 3}


def tokens(text: str, filler: set[str]) -> list[str]:
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return [t for t in text.split() if t not in filler]


def _strip(toks: list[str], phrases: list[list[str]]) -> list[str]:
    """Remove each phrase (a token sequence) wherever it occurs."""
    out = list(toks)
    for phrase in sorted(phrases, key=len, reverse=True):
        if not phrase:
            continue
        i = 0
        while i <= len(out) - len(phrase):
            if out[i:i + len(phrase)] == phrase:
                del out[i:i + len(phrase)]
            else:
                i += 1
    return out


@dataclass
class Record:
    """What the resolver knows about one side: names, ids and field values.

    Field values are sets of normalised strings, holding every value ever held —
    for an edge, both the target's id and its label.
    """

    entity_id: str | None
    names: list[str]
    ids: dict[str, set[str]] = field(default_factory=dict)
    values: dict[str, set[str]] = field(default_factory=dict)

    def name(self) -> str:
        return self.names[0] if self.names else (self.entity_id or "?")


@dataclass
class Candidate:
    entity_id: str
    name: str
    status: str                      # match | ambiguous | propose | near_miss
    layer: str                       # external_id | alias | fuzzy
    score: float
    reasons: list[str] = field(default_factory=list)
    differs: int = 0                 # separators that disagree (D53)

    def json(self) -> dict:
        return {"id": self.entity_id, "name": self.name, "status": self.status,
                "layer": self.layer, "score": round(self.score, 3),
                "reasons": self.reasons}


@dataclass
class FindResult:
    query: str
    type: str
    candidates: list[Candidate]
    vetoed: list[tuple[str, str, str]]           # (entity_id, name, why)
    deferred: list[dict]

    @property
    def strong(self) -> list[Candidate]:
        """Candidates that must be used, or explicitly rejected, before creating."""
        return [c for c in self.candidates if c.status in ("match", "ambiguous", "propose")]

    @property
    def verdict(self) -> str:
        if not self.candidates:
            return "no_match"
        return min((c.status for c in self.candidates), key=STATUS_ORDER.get)

    def json(self) -> dict:
        return {"query": self.query, "type": self.type, "verdict": self.verdict,
                "candidates": [c.json() for c in self.candidates],
                "vetoed": [{"id": i, "name": n, "why": w} for i, n, w in self.vetoed],
                "deferred": self.deferred}


# ------------------------------------------------------------------ records


def name_parts(spec: EntitySpec, rec: Record) -> None:
    """Fill `given_name`/`surname` from a name, for comparison only (D35).

    D10 promised these would be derived from `name`; D31i then found that
    splitting a name we were not told how to read produces nonsense — a peer's
    `"Cameron of Chipping Norton, L."` became the surname "Cameron of Chipping
    Norton" and the given name "L.". Both hold, because they are about different
    things. A pack that knows its names are given-name-first says so with
    `normalisation.name_order`, and then the split happens **here**, inside the
    resolver, against a record that is thrown away when the comparison ends.
    Nothing derived this way is ever written down: `analects get` shows a surname only
    where a source gave one.

    Deriving it on both sides is what makes it useful. Held values always win —
    a record that already has a surname is left alone — so only a record with
    nothing to compare gains anything, and what it gains is a veto: "Charlie
    Elphicke" is ruled out of being Natalie rather than proposed as her.

    Two guards, both found the hard way.

    **No comma.** `"Elphicke, Mrs Natalie"` is the Members API's list form, and
    reading it given-name-first yields the given name "Elphicke" — which then
    vetoes the very entity it names. A comma is the source saying it has used
    some other order, so we take it at its word and leave the name alone. The
    politics golden caught this: an alias that had always resolved stopped
    resolving.

    **Two words, and only two.** `"Lord Cameron of Chipping Norton"` and
    `"Iain Duncan Smith"` are the names D31i was about: we cannot tell a middle
    name from half a surname, or a title from either, so a name that does not
    reduce to exactly two words is left unsplit.
    """
    if spec.normalisation.name_order != "given_first":
        return
    if rec.values.get("given_name") or rec.values.get("surname"):
        return                                   # a source said so; it wins
    for name in rec.names:
        if "," in name:
            continue
        words = [w for w in name.split()
                 if w.strip(".").casefold() not in NAME_FILLER
                 and len(w.strip(".")) > 1]
        if len(words) == 2:
            rec.values["given_name"] = {words[0].casefold()}
            rec.values["surname"] = {words[1].casefold()}
            return


#: Honorifics and post-nominals that are not part of anybody's name. Kept here
#: rather than read from `normalisation.filler`, which is about matching names
#: to each other, not about which word is the surname.
NAME_FILLER = {"mr", "mrs", "ms", "miss", "dr", "sir", "dame", "lord", "lady",
               "baroness", "baron", "rt", "hon", "the", "prof", "professor",
               "mp", "of"}


def entity_record(store: Store, schema: Schema, entity_id: str,
                  statuses: tuple[str, ...] = ("merged", "staged")) -> Record:
    from .identity import members
    from .relations import entity_label

    entity = store.get("entities", entity_id)
    spec = schema.entity(entity.type)
    ids = members(store, entity_id)
    marks_e = ",".join("?" for _ in ids)
    marks_s = ",".join("?" for _ in statuses)
    rows = store.query(
        f"SELECT * FROM claims WHERE entity_id IN ({marks_e}) AND status IN ({marks_s}) "
        f"AND retracted=0 AND kind!='rumoured' ORDER BY created_at", (*ids, *statuses))
    # names in a stable order: the kept entity's primary name field first, so an
    # entity is shown by its name, not by whichever alias the database returned
    order = {f: i for i, f in enumerate(spec.identity.name_fields)}
    rows.sort(key=lambda r: (r.entity_id != entity_id, order.get(r.property, 99),
                             r.created_at))
    rec = Record(entity_id=entity_id, names=[])
    for row in rows:
        stored = json.loads(row.value)
        value = stored.get("value")
        if value is None:
            continue
        prop = row.property
        if prop in spec.identity.name_fields:
            rec.names.append(str(value))
        if prop in spec.identity.external_ids:
            rec.ids.setdefault(prop, set()).add(str(value).casefold())
        values = rec.values.setdefault(prop, set())
        values.add(str(value).casefold())
        if stored.get("ref"):
            values.add(entity_label(store, value, schema).casefold())
    name_parts(spec, rec)
    return rec


def query_record(spec: EntitySpec, text: str, fields: dict[str, str]) -> Record:
    rec = Record(entity_id=None, names=[text] if text else [])
    for key, value in fields.items():
        if key in spec.identity.name_fields and value and value != text:
            rec.names.append(value)
        if key in spec.identity.external_ids:
            rec.ids.setdefault(key, set()).add(str(value).casefold())
        rec.values.setdefault(key, set()).add(str(value).casefold())
    name_parts(spec, rec)
    return rec


# ------------------------------------------------------------------ compare


def _field_values(rec: Record, name: str) -> set[str]:
    base = name[: -len("_at_date")] if name.endswith("_at_date") else name
    return rec.values.get(base, set())


#: A token that is nothing but digits. `21` in "Apatura Project 21 Ltd" is an
#: identifier; `200MW` in "Auldhouse 200MW BESS" is a measurement, and the
#: difference is whether a unit is stuck to it.
COUNTER = re.compile(r"^\d+$")


def counters(names: list[str]) -> set[str]:
    """The bare numbers in a set of names — the ones that number a thing."""
    return {t for name in names for t in re.split(r"[\s,/()\-]+", name)
            if COUNTER.match(t)}


def veto(spec: EntitySpec, q: Record, c: Record) -> str | None:
    """A discriminator both sides hold, whose values have never overlapped."""
    for disc in spec.identity.discriminators:
        a, b = _field_values(q, disc), _field_values(c, disc)
        if a and b and not (a & b):
            return f"{disc}: {sorted(a)[0]} ≠ {sorted(b)[0]}"

    # Two names numbered differently are two things (D36b). Found twice on real
    # data, in both packs: Epoch's "Colossus 1" was proposed as "Colossus 2" in
    # slice 5, and NESO's "Apatura Project 21 Ltd" as "Apatura Project 29 Ltd" in
    # slice 9 — four separate companies, one character apart, every one of them
    # a question a person had to answer by hand.
    #
    # Only bare numbers count. A number welded to a unit is a measurement, and
    # vetoing on it would split one project across a revised capacity:
    # "Auldhouse 200MW BESS" and "Auldhouse 250MW BESS" are the same site with
    # a new number, while "Project 21" and "Project 29" never are.
    qn, cn = counters(q.names), counters(c.names)
    if qn and cn and not (qn & cn):
        return f"numbered differently: {sorted(qn)[0]} ≠ {sorted(cn)[0]}"
    return None


def separated(spec: EntitySpec, q: Record, c: Record,
              named: dict[str, set[str]]) -> list[str]:
    """Separators both sides hold, whose values have never overlapped (D53).

    Where the query does not say, a place it NAMES counts as its own: "Crusoe
    Abilene Microsoft campus" is in Abilene, whatever it left out. `named` holds
    the query's places read from its name, against the values the type holds.
    """
    out = []
    for f in spec.identity.separators:
        a = _field_values(q, f) or named.get(f, set())
        b = _field_values(c, f)
        if a and b and not (a & b):
            out.append(f"{f} differs: {sorted(a)[0]} / {sorted(b)[0]}")
    return out


def named_places(spec: EntitySpec, q: Record, records: list[Record],
                 filler: set[str]) -> dict[str, set[str]]:
    """Separator values of this type that the query's name contains whole."""
    words = {tok for n in q.names for tok in tokens(n, filler)}
    out: dict[str, set[str]] = {}
    for f in spec.identity.separators:
        if _field_values(q, f):
            continue
        for rec in records:
            for v in _field_values(rec, f):
                toks = set(tokens(v, filler))
                if toks and toks <= words:
                    out.setdefault(f, set()).add(v)
    return out


def in_block(spec: EntitySpec, q: Record, c: Record) -> bool:
    """D11: compare only within a block. A group the query cannot evaluate (it
    holds none of that group's fields) does not narrow anything."""
    blocking = spec.identity.blocking or {}

    def group_agrees(group: list[str]) -> bool | None:
        if not all(_field_values(q, f) for f in group):
            return None                          # cannot evaluate: do not narrow
        return all(_field_values(q, f) & _field_values(c, f) for f in group)

    for group in blocking.get("all_of", []):
        if group_agrees(group) is False:
            return False
    any_groups = [group_agrees(g) for g in blocking.get("any_of", [])]
    evaluable = [r for r in any_groups if r is not None]
    return not evaluable or any(evaluable)


def context_agreement(spec: EntitySpec, q: Record, c: Record,
                      common: set[tuple[str, str]] | None = None) -> list[str]:
    """Independent context both sides share (D11b).

    Counted once per base field (`constituency_at_date` IS `constituency`), and a
    field whose shared value is already part of both names — a surname — is not
    independent evidence that they are the same: it is why they looked alike.
    Found on real data: "Charlie Elphicke, MP for Dover" was being proposed as
    Natalie Elphicke on three "agreeing" fields that were really one.

    `common` holds (field, value) pairs so widely shared within this type that
    agreeing on them says nothing — `country=US` in a graph of US sites (D32f).
    """
    fields = set(spec.normalisation.strip_fields) | set(spec.identity.discriminators)
    for groups in (spec.identity.blocking or {}).values():
        for group in groups:
            fields |= set(group)
    base = {f[: -len("_at_date")] if f.endswith("_at_date") else f for f in fields}
    filler = {x.casefold() for x in spec.normalisation.filler}
    q_name = {tok for n in q.names for tok in tokens(n, filler)}
    c_name = {tok for n in c.names for tok in tokens(n, filler)}
    common = common or set()
    agree = []
    for f in sorted(base):
        shared = _field_values(q, f) & _field_values(c, f)
        shared = {v for v in shared if (f, v) not in common}
        if not shared:
            continue
        in_names = all(set(tokens(v, filler)) <= q_name and set(tokens(v, filler)) <= c_name
                       for v in shared)
        if not in_names:
            agree.append(f)
    return agree


#: Below this many entities of a type, "how common is this value" is not a
#: measurement, so every agreement counts as it did before.
MIN_POOL_FOR_COMMONNESS = 10


def common_values(records: list[Record], share: float) -> set[tuple[str, str]]:
    """(field, value) pairs held by more than `share` of a type's entities."""
    if len(records) < MIN_POOL_FOR_COMMONNESS:
        return set()
    counts: dict[tuple[str, str], int] = {}
    for rec in records:
        for f, values in rec.values.items():
            for v in values:
                counts[(f, v)] = counts.get((f, v), 0) + 1
    need = share * len(records)
    return {pair for pair, n in counts.items() if n > need}


def _leftover(spec: EntitySpec, q: Record, c: Record, a: set[str], b: set[str]) -> set[str]:
    """When one name's words all sit inside the other's, the words left over
    that are neither a qualifier, a code with a digit in it (DC1), nor a value of
    a strip field (the place, the operator) of either side. Empty when neither is inside the other, and for a
    type whose pack names no qualifiers: an organisation's "Crusoe" inside
    "Crusoe Energy Holdings" is still a proposal for a person."""
    if not spec.normalisation.qualifiers or a == b or not (a <= b or b <= a):
        return set()
    allowed = {w.casefold() for w in spec.normalisation.qualifiers}
    for rec in (q, c):
        for f in spec.normalisation.strip_fields:
            for v in _field_values(rec, f):
                allowed |= set(tokens(v, set()))
    # a word with a digit in it is a number or a building's code (DC1, LON6):
    # it tells a part from the whole, as a qualifier does
    return {w for w in a ^ b if w not in allowed and not any(ch.isdigit() for ch in w)}


def _stripped(spec: EntitySpec, name: str, context: Record, filler: set[str]) -> list[str]:
    phrases = [tokens(v, filler) for f in spec.normalisation.strip_fields
               for v in _field_values(context, f)]
    return _strip(tokens(name, filler), phrases)


# --------------------------------------------------------------------- find


def find(store: Store, schema: Schema, text: str, type_name: str, *,
         fields: dict[str, str] | None = None, exclude: set[str] | None = None,
         cfg: Config | None = None) -> FindResult:
    spec = schema.entity(type_name)
    q = query_record(spec, text, fields or {})
    # the query text may itself be an id: `analects find 4795 --type person`
    for id_name in spec.identity.external_ids:
        q.ids.setdefault(id_name, set()).add(str(text).casefold())
    return find_record(store, schema, q, type_name, exclude=exclude, cfg=cfg,
                       text=text)


def find_record(store: Store, schema: Schema, q: Record, type_name: str, *,
                exclude: set[str] | None = None, cfg: Config | None = None,
                text: str | None = None, settled: bool = False) -> FindResult:
    """The resolver proper, for a query that is already a Record — a mention, or
    an existing entity looking for its own duplicates."""
    cfg = cfg or load_config()
    spec = schema.entity(type_name)
    filler = {f.casefold() for f in spec.normalisation.filler}
    propose_at = cfg.get("resolver", "propose_threshold", default=0.85)
    near_at = cfg.get("resolver", "near_miss_threshold", default=0.6)
    exclude = set(exclude or set())
    text = text if text is not None else q.name()

    by_id: dict[str, Candidate] = {}
    vetoed: list[tuple[str, str, str]] = []
    rows = store.query("SELECT id FROM entities WHERE type=? AND status!='rejected' "
                       "ORDER BY created_at", (type_name,))
    kept_ids = []
    for row in rows:
        kept = canonical(store, row.id)
        if kept == row.id and row.id not in exclude:
            kept_ids.append(row.id)

    # Which values are so ordinary within this type that sharing one is not
    # evidence of anything (D32f). Computed once over the whole pool.
    records = {i: entity_record(store, schema, i) for i in kept_ids}
    common = common_values(list(records.values()),
                           cfg.get("resolver", "common_value_share", default=0.5))
    named = named_places(spec, q, list(records.values()), filler)

    for entity_id in kept_ids:
        if any(different(store, entity_id, other, settled=settled) for other in exclude):
            continue
        c = records[entity_id]
        name = c.name()

        # layer 1 — external ids. A shared id outranks everything, even a veto.
        shared = [k for k, vals in q.ids.items() if vals & c.ids.get(k, set())]
        if shared:
            by_id[entity_id] = Candidate(entity_id, name, "match", "external_id", 1.0,
                                         [f"same {shared[0]}"])
            continue

        why_not = veto(spec, q, c)

        # layer 2 — alias: equal names once normalised and stripped of context
        alias_hit = None
        for qn in q.names:
            q_toks = sorted(_stripped(spec, qn, c, filler))
            q_full = tokens(qn, filler)
            for cn in c.names:
                if q_toks and q_toks == sorted(_stripped(spec, cn, c, filler)):
                    alias_hit = cn
                    break
                # a name made only of its operator and its town strips to
                # nothing; the same name is still the same name (D56)
                if q_full and q_full == tokens(cn, filler):
                    alias_hit = cn
                    break
            if alias_hit:
                break
        # the best pair of names, and the best that leaves no word of its own
        # (D67e): every pair is weighed, so the verdict never depends on which
        # of an entity's names comes first
        best, own, clean = 0.0, set(), 0.0
        for qn in q.names:
            qt = tokens(qn, filler)
            for cn in c.names:
                ct = tokens(cn, filler)
                score = fuzz.token_set_ratio(" ".join(qt), " ".join(ct)) / 100
                left = _leftover(spec, q, c, set(qt), set(ct)) if score >= near_at else set()
                if not left:
                    clean = max(clean, score)
                if score > best:
                    best, own = score, left
        if own and clean >= near_at:
            best, own = clean, set()

        if why_not:
            # A veto is reported only where it decided something: a name close
            # enough to have been at least a near miss. Listing every entity in
            # another country is noise; hiding "same surname, same seat, different
            # member id" would leave a no_match with no reason.
            if alias_hit or best >= near_at:
                vetoed.append((entity_id, name, why_not))
            continue

        if alias_hit:
            by_id[entity_id] = Candidate(entity_id, name, "match", "alias", 1.0,
                                         [f"same name once normalised: {alias_hit!r}"])
            continue

        # layer 3 — fuzzy, within the block
        if not in_block(spec, q, c):
            continue
        agree = context_agreement(spec, q, c, common)
        differ = separated(spec, q, c, named)
        reasons = [f"name similarity {best:.2f}"]
        if agree:
            reasons.append(f"agrees on {', '.join(agree)}")
        reasons += differ
        # token_set_ratio scores 1.0 whenever one name's words sit inside the
        # other's: "Wexham Road … Slough" against "Slough Road". Words left over
        # that are only qualifiers or the place still allow a proposal; any other
        # word names something else, and makes it a near miss at most (D67e).
        if own:
            reasons.append(f"words of its own: {', '.join(sorted(own))}")
        if best >= propose_at and not differ and not own:
            status = "propose"
        elif best >= near_at and len(agree) >= 2 and not differ and not own:
            status = "propose"
            reasons.append("near-miss name promoted: two or more context fields agree")
        elif best >= near_at:
            # A different place counts against a match without ruling it out: it
            # stays in view as a near miss, never a proposal (D53).
            status = "near_miss"
        else:
            continue
        by_id[entity_id] = Candidate(entity_id, name, status, "fuzzy", best, reasons,
                                     differs=len(differ))

    candidates = sorted(by_id.values(),
                        key=lambda c: (STATUS_ORDER[c.status], c.differs, -c.score, c.name))
    alias_matches = [c for c in candidates if c.layer == "alias"]
    if len(alias_matches) > 1:                      # D11: never pick one
        for c in alias_matches:
            c.status = "ambiguous"
    id_matches = [c for c in candidates if c.layer == "external_id"]
    if len(id_matches) > 1:
        for c in id_matches:
            c.status = "ambiguous"
            c.reasons.append("several entities hold this id — a likely duplicate")

    return FindResult(text, type_name, candidates, vetoed,
                      _deferred_mentions(store, text, filler))


# -------------------------------------------------------------------- dupes


@dataclass
class Pair:
    a: str                  # the newer entity: merged away if confirmed
    b: str                  # the older entity: kept
    a_name: str
    b_name: str
    status: str
    layer: str
    reasons: list[str]

    def json(self) -> dict:
        return {"merge": self.a, "into": self.b, "names": [self.a_name, self.b_name],
                "status": self.status, "layer": self.layer, "reasons": self.reasons}


def dupes(store: Store, schema: Schema, type_name: str | None = None, *,
          since: str | None = None, cfg: Config | None = None) -> list[Pair]:
    """Pairs of existing entities the resolver thinks are the same (D21).

    Runs the resolver with each entity as the query. A shared external id is the
    strongest signal and is listed first. Pairs recorded as different (`analects
    not-same`) and pairs with a merge already staged are skipped. With `since`,
    only entities merged since then are checked (the auto-check after `analects merge`).
    """
    from .identity import different

    types = [type_name] if type_name else schema.concrete_types()
    pairs: dict[tuple[str, str], Pair] = {}
    for t in types:
        sql = "SELECT * FROM entities WHERE type=? AND status='merged'"
        params: list = [t]
        if since:
            sql += " AND merged_at >= ?"
            params.append(since)
        for row in store.query(sql + " ORDER BY created_at", params):
            if canonical(store, row.id) != row.id:
                continue
            rec = entity_record(store, schema, row.id, statuses=("merged",))
            if not rec.names and not rec.ids:
                continue
            result = find_record(store, schema, rec, t, exclude={row.id}, cfg=cfg)
            for c in result.strong:
                older, newer = sorted([row, store.get("entities", c.entity_id)],
                                      key=lambda e: e.created_at)
                key = (newer.id, older.id)
                if key in pairs or different(store, older.id, newer.id):
                    continue
                if store.query("SELECT 1 FROM decisions WHERE kind='same_as' "
                               "AND status='staged' AND ((a_id=? AND b_id=?) OR "
                               "(a_id=? AND b_id=?))", (newer.id, older.id, older.id, newer.id)):
                    continue
                names = {row.id: rec.name(), c.entity_id: c.name}
                pairs[key] = Pair(newer.id, older.id, names[newer.id], names[older.id],
                                  c.status, c.layer, c.reasons)
    return sorted(pairs.values(), key=lambda p: (p.layer != "external_id",
                                                 STATUS_ORDER[p.status], p.a_name))


def render_dupes(pairs: list[Pair]) -> str:
    if not pairs:
        return "no likely duplicates."
    lines = []
    for p in pairs:
        lines.append(f"{p.status:<9} {p.layer:<11} {p.a_name!r} ({p.a}) \u2192 "
                     f"{p.b_name!r} ({p.b})  \u2014 {'; '.join(p.reasons)}")
    lines.append("merge with `analects merge-entities <a> <b> --why ...` (it waits for "
                 "confirmation), or record `analects not-same <a> <b> --why ...`")
    return "\n".join(lines)


def _deferred_mentions(store: Store, text: str, filler: set[str]) -> list[dict]:
    """Open deferred items that mention the query (D14c): a parked fact resurfaces
    when someone researches what it was about."""
    from .notes import open_deferred
    q = " ".join(tokens(text, filler))
    if len(q) < 4:
        return []
    out = []
    for d in open_deferred(store):
        if fuzz.partial_ratio(q, " ".join(tokens(d.text, filler))) >= 85:
            out.append({"id": d.id, "text": d.text, "reason": d.reason})
    return out


def render_find(result: FindResult) -> str:
    lines = [f"find {result.query!r} [{result.type}]: {result.verdict}"]
    for c in result.candidates:
        lines.append(f"  {c.status:<9} {c.layer:<11} {c.score:.2f}  {c.entity_id}  {c.name}"
                     f"  — {'; '.join(c.reasons)}")
    for entity_id, name, why in result.vetoed:
        lines.append(f"  vetoed                     {entity_id}  {name}  — {why}")
    for d in result.deferred:
        lines.append(f"  deferred item mentions this: {d['id']}  “{d['text']}”")
    if result.verdict == "no_match":
        lines.append("  nothing to reuse: `analects add entity` may create it "
                     "(`--rejected-candidates none`)")
    elif result.verdict == "match":
        lines.append(f"  this is it: write to {result.candidates[0].entity_id}")
    elif result.verdict == "ambiguous":
        lines.append("  more than one entity answers to this — they may be "
                     "duplicates: `analects dupes`, then `analects merge-entities`")
    elif result.strong:
        lines.append("  use an existing entity, or create a new one naming these in "
                     "`--rejected-candidates` (a fuzzy proposal needs a human to decide)")
    return "\n".join(lines)


def fixture_verdict(result: FindResult, expected_id: str) -> tuple[str, str | None]:
    """How a pack fixture's `a` came back: match / propose / no_match, and the layer."""
    for c in result.candidates:
        if c.entity_id == expected_id:
            if c.status in ("match", "ambiguous"):
                return "match", c.layer
            if c.status == "propose":
                return "propose", c.layer
            return "no_match", c.layer
    return "no_match", None


__all__ = ["Candidate", "FindResult", "Pair", "Record", "dupes", "entity_record", "find",
           "find_record", "fixture_verdict", "render_dupes", "render_find", "tokens"]
