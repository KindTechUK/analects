"""Does a claim's own quote say its value? (D49b)

Every event's quote is checked against its page before it is stored (hard rule
6), but a quote that is really there may still not say what the claim says: an
agent can quote "the campus is planned at 1.2 GW" and write 1,500 MW. This
module reads the quote against the value and answers one of three things:

    supported       the quote states the value (1.2 GW for 1,200 MW; "broke
                    ground" for construction; the date the step happened)
    not_supported   the quote states something else in its place (1.5 GW, a
                    different month)
    unclear         the rules cannot tell: a paraphrase, no number, several dates

The rules are deterministic and are computed when read, never stored, so the
same rows always give the same answer. What they leave unclear goes to a checker
agent, whose judgement is recorded as its own, beside the rule's, and never
replaces it (`judgements`). Neither ever merges anything: support sorts and
filters the review queue, and a person decides.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ..packs.loader import Schema
from .sources import normalise_text
from .store import Row, Store
from .values import SCALES, SYMBOLS, UNIT_SCALES, ValueError_, parse_date, render_value

VERDICTS = ("supported", "unclear", "not_supported")
#: how far apart two numbers may be and still be the same figure written
#: differently (1.2 GW is 1,200 MW; 1,199.6 rounds)
TOLERANCE = 0.005

MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"])}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9

NUMBER_RE = re.compile(
    r"(?<![\w.])(?P<cur>[$£€¥]|[A-Z]{3}\s)?\s*(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<scale>bn|billion|million|mn|m|k|thousand|tn|trillion)\b)?"
    r"(?:\s*(?P<unit>[A-Za-z]{2,8})\b)?")
WORD_SCALES = {"billion": 1e9, "million": 1e6, "mn": 1e6, "thousand": 1e3, "trillion": 1e12,
               **SCALES}
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?\b")
DAY_MONTH_YEAR = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)\.?,?\s+(\d{4})\b")
MONTH_DAY_YEAR = re.compile(r"\b([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")
MONTH_YEAR = re.compile(r"\b([a-z]+)\.?,?\s+(\d{4})\b")
QUARTER = re.compile(r"\b(?:q([1-4])\s+(\d{4})|(\d{4})[\s-]q([1-4]))\b")
YEAR = re.compile(r"\b(19\d{2}|20\d{2})\b")


@dataclass
class Support:
    verdict: str
    why: str

    def json(self) -> dict:
        return {"verdict": self.verdict, "why": self.why}


# --------------------------------------------------------------------- rules


def rule_support(store: Store, schema: Schema, claim: Row) -> Support:
    """What the rules say about one claim or relation and its own quote."""
    event = store.get("events", claim.event_id)
    if event is None:
        return Support("unclear", "no event")
    quote = event.quote
    entity = store.get("entities", claim.entity_id)
    value = json.loads(claim.value)
    if claim.retracted:
        return Support("unclear", "a withdrawal: read whether the source takes it back")
    if claim.kind == "derived":
        return Support("unclear", "derived: check the method and its inputs, not the quote")
    spec = None
    if entity is not None:
        try:
            spec = schema.entity(entity.type).prop(claim.property)
        except Exception:                       # an edge
            spec = None

    if value.get("ref"):
        found = _says_value(quote, _names(store, schema, value["value"]))
        said = Support("supported", "names it") if found else \
            Support("unclear", "the quote does not name it")
    elif spec is None:
        said = Support("unclear", "not a property the rules can read")
    elif spec.type in ("number", "integer"):
        said = _number(quote, value, spec.unit)
    elif spec.type == "money":
        said = _money(quote, value)
    elif spec.type == "date":
        said = _date(quote, value["value"], value.get("precision") or "day")
    elif spec.type == "enum":
        said = _enum(quote, value["value"], spec)
    else:
        text = value.get("value")
        said = Support("supported", "says it") if isinstance(text, str) and \
            _says_value(quote, [text]) else Support("unclear", "the quote does not say it")

    when = claim.get("valid_from")
    status_prop = _status_property(schema, entity.type) if entity else None
    if when and said.verdict == "supported" and _as_read(store, spec, claim, event, status_prop):
        return Support("supported", f"{said.why}, as read on {when}")
    if when and said.verdict != "not_supported":
        precision = _precision(when)
        dated = _date(quote, when, precision)
        if dated.verdict == "not_supported":
            return Support("not_supported", f"{said.why}; but {dated.why}")
        if dated.verdict == "unclear":
            coarser = _coarser_match(quote, when, precision)
            if coarser:
                return Support("unclear", f"{said.why}; the quote gives only {coarser}, "
                                          f"not {when}")
            return Support("unclear", f"{said.why}; the date {when} is not in the quote")
        return Support(said.verdict, f"{said.why}, on {when}" if said.verdict == "supported"
                       else said.why)
    if not when and claim.property == status_prop and said.verdict == "supported":
        return Support("unclear", f"{said.why}, but not when: a step needs the date "
                                  f"it happened (D49d)")
    return said


def _number(quote: str, value: dict, unit: str | None) -> Support:
    targets = [value[k] for k in ("value", "low", "high") if isinstance(value.get(k), (int, float))]
    if not targets:
        return Support("unclear", "no figure to look for")
    numbers, in_unit = [], []
    for m in NUMBER_RE.finditer(quote):
        if m.group("cur"):
            continue                            # money, not this figure
        n = float(m.group("num").replace(",", ""))
        scale = m.group("scale")
        if scale and scale.lower() in WORD_SCALES:
            n *= WORD_SCALES[scale.lower()]
        written = (m.group("unit") or "").upper()
        if unit and written:
            factor = 1.0 if written == unit.upper() else UNIT_SCALES.get((written, unit.upper()))
            if factor is not None:
                in_unit.append(n * factor)
                continue
        if not scale and 1900 <= n <= 2100 and n == int(n) and "," not in m.group("num"):
            continue                            # a year
        numbers.append(n)
    shown = render_value(value)
    slack = 0.05 if value.get("approx") else TOLERANCE
    if all(any(_same(t, n, slack) for n in in_unit + numbers) for t in targets):
        return Support("supported", f"says {shown}")
    if in_unit:
        said = ", ".join(f"{n:g} {unit}" for n in in_unit[:3])
        return Support("not_supported", f"says {said}, not {shown}")
    return Support("unclear", f"no figure in {unit or 'its unit'} that is {shown}")


def _money(quote: str, value: dict) -> Support:
    amount, currency = value.get("value"), value.get("currency")
    if not isinstance(amount, (int, float)):
        return Support("unclear", "no amount to look for")
    seen = []
    for m in NUMBER_RE.finditer(quote):
        cur = (m.group("cur") or "").strip()
        code = SYMBOLS.get(cur, cur.upper()) if cur else None
        unit = (m.group("unit") or "").upper()
        if not code and len(unit) == 3 and unit.isalpha():
            code = unit
        if not code:
            continue
        n = float(m.group("num").replace(",", ""))
        scale = (m.group("scale") or "").lower()
        n *= WORD_SCALES.get(scale, 1)
        seen.append((n, code))
    if any(_same(amount, n) and c == currency for n, c in seen):
        return Support("supported", f"says {render_value(value)}")
    same_currency = [(n, c) for n, c in seen if c == currency]
    if same_currency:
        return Support("not_supported", f"says {currency} {same_currency[0][0]:,.0f}, "
                                        f"not {render_value(value)}")
    return Support("unclear", f"no {currency} amount in the quote")


def _date(quote: str, value: str, precision: str) -> Support:
    dates = _dates(quote)
    want = _at(value, precision)
    if want is None:
        return Support("unclear", f"cannot read {value!r} as a date")
    comparable = {d for d in (_coarsen(x, precision) for x in dates) if d}
    if want in comparable:
        return Support("supported", f"says {value}")
    if len(comparable) == 1:
        return Support("not_supported", f"says {next(iter(comparable))}, not {value}")
    return Support("unclear", "several dates, none of them this one" if comparable
                   else "no date in the quote")


def _enum(quote: str, value: str, spec) -> Support:
    phrases = spec.value_phrases or {}

    def says(v: str) -> bool:
        return _says_value(quote, [v, v.replace("_", " "), *phrases.get(v, [])])
    if says(value):
        return Support("supported", f"says {value}")
    others = [v for v in (spec.values or []) if v != value and says(v)]
    if others:
        return Support("not_supported", f"says {others[0]}, not {value}")
    return Support("unclear", f"does not say {value} in words the pack knows")


# ------------------------------------------------------------------ helpers


def _says_value(quote: str, phrases: list[str]) -> bool:
    text = f" {_words(quote)} "
    return any(p and f" {_words(p)} " in text for p in phrases)


def _words(text: str) -> str:
    return re.sub(r"[^\w$£€¥%]+", " ", normalise_text(text)).strip()


def _same(a: float, b: float, slack: float = TOLERANCE) -> bool:
    return a == b or abs(a - b) <= slack * max(abs(a), abs(b))


def _precision(value: str) -> str:
    try:
        return parse_date(value)[1]
    except ValueError_:
        return "day"


def _at(value: str, precision: str) -> str | None:
    try:
        value, p = parse_date(value[:10] if precision == "day" else value)
    except ValueError_:
        return None
    return _coarsen(value, precision)


def _coarsen(value: str, precision: str) -> str | None:
    """A date read at `precision`, or None when it says less than that."""
    if precision == "year":
        return value[:4]
    if precision == "quarter":
        if "-Q" in value:
            return value
        if len(value) >= 7 and value[4] == "-" and value[5:7].isdigit():
            return f"{value[:4]}-Q{(int(value[5:7]) - 1) // 3 + 1}"
        return None
    if precision == "half":
        if "-H" in value:
            return value
        if len(value) >= 7 and value[5:7].isdigit():
            return f"{value[:4]}-H{1 if int(value[5:7]) <= 6 else 2}"
        return None
    if precision == "month":
        return value[:7] if len(value) >= 7 and value[5:7].isdigit() else None
    return value[:10] if len(value) >= 10 else None


def _coarser_match(quote: str, value: str, precision: str) -> str | None:
    """The date at a coarser precision, when that is what the quote says: a day
    claimed from "since July 2024" is really a month."""
    finer = ["day", "month", "quarter", "half", "year"]
    if precision not in finer:
        return None
    for p in finer[finer.index(precision) + 1:]:
        want = _coarsen(value, p)
        # only a date the quote WRITES at that precision: "3 July 2024" does not
        # say "July 2024" for a claim of 5 July
        if want and want in {d for d in (_coarsen(x, p) for x in _dates(quote)
                                         if len(x) <= len(want)) if d}:
            return want
    return None


def _dates(quote: str) -> list[str]:
    """Every date the quote writes, as ISO text at the precision it is written."""
    text = normalise_text(quote)
    out: list[str] = []
    taken: list[tuple[int, int]] = []

    def add(span, iso):
        if any(s <= span[0] < e or s < span[1] <= e for s, e in taken):
            return
        taken.append(span)
        out.append(iso)

    for m in ISO_DATE.finditer(text):
        y, mo, d = m.group(1), m.group(2), m.group(3)
        add(m.span(), f"{y}-{mo}-{d}" if d else f"{y}-{mo}")
    for m in DAY_MONTH_YEAR.finditer(text):
        if m.group(2) in MONTHS:
            add(m.span(), f"{m.group(3)}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}")
    for m in MONTH_DAY_YEAR.finditer(text):
        if m.group(1) in MONTHS:
            add(m.span(), f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}")
    for m in MONTH_YEAR.finditer(text):
        if m.group(1) in MONTHS:
            add(m.span(), f"{m.group(2)}-{MONTHS[m.group(1)]:02d}")
    for m in QUARTER.finditer(text):
        q, y = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        add(m.span(), f"{y}-Q{q}")
    for m in YEAR.finditer(text):
        add(m.span(), m.group(1))
    return out


def _names(store: Store, schema: Schema, entity_id: str) -> list[str]:
    entity = store.get("entities", entity_id)
    if entity is None:
        return []
    fields = schema.name_fields(entity.type)
    marks = ",".join("?" for _ in fields)
    rows = store.query(
        f"SELECT value FROM claims WHERE entity_id=? AND property IN ({marks}) "
        "AND status!='rejected' AND retracted=0", (entity_id, *fields))
    names = [json.loads(r.value).get("value") for r in rows]
    return [n for n in names if isinstance(n, str) and len(n) >= 3]


def _as_read(store: Store, spec, claim: Row, event: Row, status_prop: str | None) -> bool:
    """A value an authority's own page shows as it stands (a count, a deadline),
    dated by the day it was read: no page prints that day, so the quote is not
    asked for it (D49g). A status is a dated step, never this (D49d)."""
    if spec is None or spec.temporal != "valid_range" or claim.property == status_prop:
        return False
    source = store.get("sources", event.source_id)
    return source is not None and source.get("source_type") == "official_record" \
        and claim.get("valid_from") == (claim.get("created_at") or "")[:10]


def _status_property(schema: Schema, type_name: str) -> str | None:
    spec = schema.entity(type_name)
    if spec.status_machine:
        return spec.status_machine.property
    return "status" if "status" in spec.properties else None


# ------------------------------------------------------------ with a checker


def checker_verdict(store: Store, target_id: str) -> dict | None:
    """The latest judgement a checker recorded on this row, if any."""
    rows = store.query("SELECT * FROM judgements WHERE target_id=? "
                       "ORDER BY created_at DESC, id DESC LIMIT 1", (target_id,))
    if not rows:
        return None
    r = rows[0]
    by = f"{r.contributor or ''}/{r.agent}" if r.agent else (r.contributor or "?")
    return {"verdict": r.verdict, "why": r.why, "by": by, "at": r.created_at[:10]}


def support_of(store: Store, schema: Schema, claim: Row) -> dict:
    """The rule's verdict, a checker's if one judged, and the one to sort by: the
    checker's where there is one, since it was asked because the rule could not
    tell."""
    rule = rule_support(store, schema, claim)
    checker = checker_verdict(store, claim.id)
    return {"verdict": checker["verdict"] if checker else rule.verdict,
            "rule": rule.json(), "checker": checker}


def render_support(s: dict) -> str:
    line = f"rule: {s['rule']['verdict']} — {s['rule']['why']}"
    if s.get("checker"):
        c = s["checker"]
        line += f" · checker ({c['by']}): {c['verdict']}" + (f" — {c['why']}"
                                                                 if c.get("why") else "")
    return line
