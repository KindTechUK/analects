"""Parsing and normalising claim values.

Point values of every declared type, partial-precision dates, ranges and
approximations (D19).

Stored shape:  {"value": <normalised>, "raw": "<as written>", "unit": "MW",
                "currency": "USD", "precision": "month",
                "low": 96, "high": 100, "approx": true}

A value is a POINT (`value`), a RANGE (`low`/`high`, either end optional) or a
point with a range around it. `approx` marks "~200", "about", "roughly".

Equality is exact after normalisation — 96 MW and 100 MW are two values, and the
property is contested — with two exceptions: an `approx` value tolerates
`approx_tolerance` (±5% by default), and a point agrees with a range that
contains it. Money never converts, so two currencies never agree.
"""

from __future__ import annotations

import re
from datetime import date

from ..packs.loader import PropertySpec

MONEY_RE = re.compile(
    r"^(?P<cur>[A-Z]{3}|[$£€¥])?\s*(?P<num>-?[\d,]+(?:\.\d+)?)\s*"
    r"(?P<scale>k|m|bn|b|tn)?\s*(?P<cur2>[A-Z]{3})?$",
    re.IGNORECASE,
)
SCALES = {"k": 1e3, "m": 1e6, "b": 1e9, "bn": 1e9, "tn": 1e12}
SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY"}
APPROX_PREFIX = re.compile(r"^(~|about|approx\.?|approximately|circa|c\.|around|roughly)\s*",
                           re.IGNORECASE)
UPTO_PREFIX = re.compile(r"^(up to|at most|no more than|max(?:imum)? of)\s*", re.IGNORECASE)
ATLEAST_PREFIX = re.compile(r"^(at least|more than|over|north of|min(?:imum)? of)\s*",
                            re.IGNORECASE)
RANGE_SPLIT = re.compile(r"\s*(?:-|–|—|to)\s*")
UNIT_SCALES = {                     # normalise to the property's declared unit
    ("GW", "MW"): 1000.0, ("KW", "MW"): 0.001, ("MW", "MW"): 1.0,
    ("GWH", "MWH"): 1000.0, ("MWH", "MWH"): 1.0,
    ("ACRES", "ACRES"): 1.0, ("HECTARES", "ACRES"): 2.47105,
}

DATE_FORMATS = [
    (re.compile(r"^(\d{4})$"), "year"),
    (re.compile(r"^(\d{4})-([Hh][12])$"), "half"),
    (re.compile(r"^(\d{4})-([Qq][1-4])$"), "quarter"),
    (re.compile(r"^(\d{4})-(\d{2})$"), "month"),
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})$"), "day"),
]


class ValueError_(ValueError):
    """Raised with a message aimed at the agent, naming the fix."""


def parse_date(text: str) -> tuple[str, str]:
    """Return (normalised, precision). Partial dates are first-class (D18)."""
    text = text.strip()
    for pattern, precision in DATE_FORMATS:
        if pattern.match(text):
            return text.upper() if precision in ("half", "quarter") else text, precision
    raise ValueError_(
        f"{text!r} is not a date. Use 2026, 2026-H2, 2026-Q3, 2026-06 or 2026-06-14.")


def date_bounds(value: str, precision: str) -> tuple[date, date]:
    """A partial date compares as the range it covers."""
    if precision == "day":
        d = date.fromisoformat(value)
        return d, d
    if precision == "month":
        y, m = (int(x) for x in value.split("-"))
        last = 31
        while True:
            try:
                return date(y, m, 1), date(y, m, last)
            except ValueError:
                last -= 1
    if precision == "quarter":
        y, q = int(value[:4]), int(value[-1])
        start_month = 1 + (q - 1) * 3
        end_month = start_month + 2
        _, end = date_bounds(f"{y}-{end_month:02d}", "month")
        return date(y, start_month, 1), end
    if precision == "half":
        y, h = int(value[:4]), int(value[-1])
        return (date(y, 1, 1), date(y, 6, 30)) if h == 1 else (date(y, 7, 1), date(y, 12, 31))
    y = int(value)
    return date(y, 1, 1), date(y, 12, 31)


def _bounds_of(text: str) -> tuple[str, str] | None:
    text = text.strip()
    if len(text) > 10 and text[10] in "T " and text[4] == "-":
        text = text[:10]                   # a timestamp: its day
    try:
        value, precision = parse_date(text)
        lo, hi = date_bounds(value, precision)
    except ValueError:
        return None
    return lo.isoformat(), hi.isoformat()


def start_bound(text: str | None) -> str | None:
    """The first day a date could mean, as ISO text (D52).

    Validity dates are stored as the source wrote them — `2026`, `2026-06`,
    `2026-06-12` — and compared as text they misorder: "2026-06-12" sorts after
    "2026". Compare the range a date covers instead. Text that is not a date is
    returned unchanged.
    """
    if not text:
        return text
    bounds = _bounds_of(text)
    return bounds[0] if bounds else text


def end_bound(text: str | None) -> str | None:
    """The last day a date could mean: `valid_to: 2026` holds through December."""
    if not text:
        return text
    bounds = _bounds_of(text)
    return bounds[1] if bounds else text


def parse_money(text: str) -> tuple[float, str]:
    m = MONEY_RE.match(text.strip())
    if not m:
        raise ValueError_(
            f"{text!r} is not a money value. Write it with its currency: "
            f"'$2.5bn', 'USD 2500000000', '£25,000'. Money is never converted (D19).")
    currency = m.group("cur") or m.group("cur2")
    if not currency:
        raise ValueError_(
            f"{text!r} has no currency. Money keeps the currency of its source and "
            f"is never converted — write '$2.5bn' or 'EUR 2.5bn'.")
    currency = SYMBOLS.get(currency, currency.upper())
    number = float(m.group("num").replace(",", ""))
    scale = m.group("scale")
    if scale:
        number *= SCALES[scale.lower()]
    return number, currency


def parse_number(text: str, unit: str | None) -> dict:
    """Parse a number that may be a range, an approximation, or open-ended.

    "1.2 GW" -> 1200 MW        "~200" -> point, approx
    "up to 5 GW" -> high only  "at least 96" -> low only
    "96-100" -> range          "96" -> point
    """
    out: dict = {}
    text = text.strip()

    if APPROX_PREFIX.match(text):
        out["approx"] = True
        text = APPROX_PREFIX.sub("", text, count=1).strip()
    open_high = bool(UPTO_PREFIX.match(text))
    open_low = bool(ATLEAST_PREFIX.match(text))
    if open_high:
        text = UPTO_PREFIX.sub("", text, count=1).strip()
    if open_low:
        text = ATLEAST_PREFIX.sub("", text, count=1).strip()

    parts = [p for p in RANGE_SPLIT.split(text) if p.strip()]
    numbers = [_number_with_unit(p, unit) for p in parts]

    if len(numbers) > 2:
        raise ValueError_(f"{text!r} is not a number or a range")
    if len(numbers) == 2:
        low, high = sorted(numbers)
        out.update(low=low, high=high)
    elif open_high:
        out["high"] = numbers[0]
    elif open_low:
        out["low"] = numbers[0]
    else:
        out["value"] = numbers[0]
    if unit:
        out["unit"] = unit
    return out


def _number_with_unit(text: str, target_unit: str | None) -> float:
    """Read '1.2 GW' as 1200 when the property is in MW (D19: units normalise)."""
    m = re.match(r"^(-?[\d,]+(?:\.\d+)?)\s*([A-Za-z%]*)$", text.strip())
    if not m:
        raise ValueError_(f"{text!r} is not a number")
    number = float(m.group(1).replace(",", ""))
    written_unit = m.group(2).upper()
    if not written_unit or not target_unit:
        return number
    if written_unit == target_unit.upper():
        return number
    factor = UNIT_SCALES.get((written_unit, target_unit.upper()))
    if factor is None:
        raise ValueError_(
            f"cannot read {text!r} as {target_unit}. Convert it yourself and store "
            f"the conversion as a derived claim, or write it in {target_unit}.")
    return number * factor


def parse_value(spec: PropertySpec, prop_name: str, raw: str,
                low: str | None = None, high: str | None = None) -> dict:
    """Coerce a written value into the stored JSON shape."""
    raw = raw.strip()
    out: dict = {"raw": raw}

    if spec.type == "enum":
        if raw not in (spec.values or []):
            raise ValueError_(
                f"{raw!r} is not a value of {prop_name}. "
                f"Allowed: {', '.join(spec.values or [])}")
        out["value"] = raw
    elif spec.type in ("integer", "number"):
        parsed = parse_number(raw, spec.unit)
        if spec.type == "integer":
            for key in ("value", "low", "high"):
                if key in parsed:
                    parsed[key] = int(round(parsed[key]))
        out.update(parsed)
    elif spec.type == "date":
        value, precision = parse_date(raw)
        out["value"], out["precision"] = value, precision
    elif spec.type == "money":
        amount, currency = parse_money(raw)
        out["value"], out["currency"] = amount, currency
    elif spec.type == "entity_ref":
        out["value"] = raw
    else:                                            # string
        out["value"] = raw

    if low is not None or high is not None:
        if spec.type not in ("number", "integer", "money"):
            raise ValueError_(f"{prop_name} takes no range: --low/--high apply to "
                              f"numbers and money")
        if low is not None:
            out["low"] = parse_number(low, spec.unit).get("value")
        if high is not None:
            out["high"] = parse_number(high, spec.unit).get("value")

    _check_shape(spec, prop_name, out)
    return out


def _check_shape(spec: PropertySpec, prop_name: str, stored: dict) -> None:
    has_range = "low" in stored or "high" in stored
    has_point = "value" in stored
    if spec.value_shape == "point" and has_range:
        raise ValueError_(
            f"{prop_name} holds a single value, not a range. Store the figure you "
            f"can quote, or the range as two claims.")
    if spec.value_shape == "range" and has_point and not has_range:
        raise ValueError_(f"{prop_name} holds a range: give --low and/or --high")
    if not has_point and not has_range:
        raise ValueError_(f"{prop_name} got no value")


# ------------------------------------------------------------------ equality


def value_key(stored: dict) -> str:
    """A canonical key for grouping claims that assert the same thing."""
    parts = [str(stored.get("value")), str(stored.get("low")), str(stored.get("high")),
             str(stored.get("unit")), str(stored.get("currency"))]
    return "|".join(parts)


def agrees(a: dict, b: dict, tolerance: float = 0.05) -> bool:
    """Do two stored values assert the same thing? (D19)

    Exact after normalisation, with two exceptions: `approx` tolerates a band,
    and a point agrees with a range containing it. Different currencies never
    agree, because money is never converted.
    """
    if a.get("currency") != b.get("currency"):
        return False
    if a.get("unit") != b.get("unit"):
        return False
    # Two relations to the same entity disagree if their attributes differ:
    # voting aye and voting no on the same division is a conflict, not a repeat.
    if (a.get("attributes") or {}) != (b.get("attributes") or {}):
        return False

    a_num, b_num = _is_numeric(a), _is_numeric(b)
    if not a_num or not b_num:
        return a.get("value") == b.get("value")

    if value_key(a) == value_key(b):
        return True

    a_point, b_point = a.get("value"), b.get("value")
    if a_point is not None and b_point is not None:
        if a.get("approx") or b.get("approx"):
            scale = max(abs(a_point), abs(b_point)) or 1.0
            return abs(a_point - b_point) / scale <= tolerance
        return a_point == b_point

    # point vs range: the range corroborates the point when it contains it
    point = a_point if a_point is not None else b_point
    other = b if a_point is not None else a
    if point is not None:
        low, high = other.get("low"), other.get("high")
        return (low is None or point >= low) and (high is None or point <= high)
    return False


def _is_numeric(stored: dict) -> bool:
    for key in ("value", "low", "high"):
        if isinstance(stored.get(key), (int, float)):
            return True
    return False


#: How much of an entity's name to show when it is standing in as a label on
#: somebody else's line. A `statement` is named by the words that were said, and
#: a minister's answer runs to fifteen hundred characters — printed in full it
#: buried every other relation on the page, and a brief capped near 400 tokens
#: blew straight past it (D38b). Read the statement itself for the whole thing.
LABEL_WIDTH = 90


def as_label(text: str) -> str:
    """An entity's name, cut to fit on somebody else's line (D38b)."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= LABEL_WIDTH else text[:LABEL_WIDTH].rstrip() + "…"


def render_value(stored: dict) -> str:
    if stored.get("ref"):
        label = as_label(stored.get("label") or stored.get("value") or "")
        attributes = stored.get("attributes") or {}
        suffix = f" ({', '.join(f'{k}={v}' for k, v in sorted(attributes.items()))})" \
            if attributes else ""
        return f"{label}{suffix}"
    unit = stored.get("unit")
    currency = stored.get("currency")

    def fmt(number) -> str:
        if number is None:
            return ""
        if currency:
            return f"{currency} {number:,.0f}"
        if isinstance(number, float) and number.is_integer():
            number = int(number)
        return f"{number:,}" if isinstance(number, int) else str(number)

    point, low, high = stored.get("value"), stored.get("low"), stored.get("high")
    if point is not None:
        text = fmt(point) if isinstance(point, (int, float)) else str(point)
        if stored.get("approx"):
            text = f"~{text}"
        if low is not None or high is not None:
            text += f" ({fmt(low) or '?'}\u2013{fmt(high) or '?'})"
    elif low is not None and high is not None:
        text = f"{fmt(low)}\u2013{fmt(high)}"
    elif high is not None:
        text = f"\u2264{fmt(high)}"
    elif low is not None:
        text = f"\u2265{fmt(low)}"
    else:
        text = "\u2014"
    return f"{text} {unit}" if unit and not currency else text
