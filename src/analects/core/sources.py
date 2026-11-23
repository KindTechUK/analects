"""Sources and events.

A SOURCE is a document, keyed by its normalised URL. An EVENT is one observation
inside it: source + locator + quote (D15).

Hard rule 6: a quote that is not present in the supplied source text is refused.
That is the cheapest possible defence against a hallucinated or mis-transcribed
value, and it runs at write time, before anything reaches the graph.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import unicodedata
import zlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from ..ids import new_id
from ..packs.loader import Schema
from .store import Row, Store, utcnow

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "mc_cid", "mc_eid", "ref", "ref_src", "s", "sh",
}

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {
    ord("‘"): "'", ord("’"): "'", ord("‚"): "'", ord("′"): "'",
    ord("“"): '"', ord("”"): '"', ord("„"): '"', ord("″"): '"',
    ord(" "): " ",
}


class SourceError(Exception):
    """Raised when an event cannot be written. The message tells the agent what to do."""


def normalise_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = "https" if parts.scheme in ("http", "https", "") else parts.scheme
    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query)
                       if k.lower() not in TRACKING_PARAMS])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, query, ""))


def domain_of(url: str) -> str:
    return urlsplit(normalise_url(url)).netloc


def normalise_text(text: str) -> str:
    """Fold the differences that are never meaningful in a quote."""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_DASHES).translate(_QUOTES)
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()


def quote_key(quote: str) -> str:
    return hashlib.sha256(normalise_text(quote).encode()).hexdigest()[:32]


@functools.lru_cache(maxsize=32)
def _matchable(text: str) -> str:
    """Text as a quote is looked for in it: normalised, and without the space a
    stripped tag leaves before punctuation ("Construction</a>, Southland" reads
    "Construction , Southland" once the markup is gone; D56).

    Kept for the last 32 texts (a page runs to a million characters): one page is
    checked against every quote taken from it, and normalising a long page each
    time was most of an import."""
    return re.sub(r" ([,.;:!?)])", r"\1", normalise_text(text))


def verify_quote(quote: str, text: str) -> bool:
    return _matchable(quote) in _matchable(text)


#: Below this many characters, a quote has to nearly pinpoint a passage to be
#: evidence. Chosen against the corpus: the shortest quote anywhere in the repo
#: is 18 characters and every one of them occurs exactly once (D42).
DISTINCTIVE_CHARS = 25
#: More occurrences than this and a short quote is not locating anything. Two is
#: deliberate headroom: a name mentioned twice still narrows to two places, and
#: the locator says which. "the" appears 39 times on one page we import.
DISTINCTIVE_OCCURRENCES = 2


def occurrences(quote: str, text: str) -> int:
    return _matchable(text).count(_matchable(quote))


def quote_locates(quote: str, text: str) -> tuple[bool, int]:
    """Does this quote point at a passage, or could it have come from anywhere?

    Hard rule 6 asks whether the words are in the document. That is necessary
    and, on its own, weak: "the" is in every document ever written, and a claim
    quoting it is verified by a check that proved nothing (D42).
    """
    found = occurrences(quote, text)
    if found == 0:
        # not there at all locates nothing: presence used to be left to
        # `verify_quote`, and a caller using this alone passed a quote that is
        # not in the text (found with a researcher's "ten" against "10")
        return False, 0
    if len(normalise_text(quote)) >= DISTINCTIVE_CHARS:
        return True, found
    return found <= DISTINCTIVE_OCCURRENCES, found


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def store_capture(store: Store, source_id: str, text: str) -> str:
    """Archive this reading of the source, if it is one we do not already hold.

    Captures are append-only (D41). Two differing captures of one URL is not a
    conflict to resolve — it is a page that changed, or a register queried
    twice, and both are worth keeping.
    """
    sha = text_sha(text)
    held = store.query("SELECT * FROM captures WHERE source_id=? AND sha=? LIMIT 1",
                       (source_id, sha))
    if held and held[0].get("withheld"):
        # A dataset carried this reading without its words (D47d); the reader
        # has the very same text in hand (the sha matches), so fill it in.
        store.db.execute("UPDATE captures SET body=?, withheld=0 WHERE id=?",
                         (zlib.compress(text.encode()), held[0].id))
        store.commit()
    if not held:
        store.insert("captures", {
            "id": new_id("capture"),
            "source_id": source_id,
            "sha": sha,
            "body": zlib.compress(text.encode()),
            "chars": len(text),
            "captured_at": utcnow(),
        })
    return sha


def captures(store: Store, source_id: str) -> list[Row]:
    return store.query(
        "SELECT * FROM captures WHERE source_id=? ORDER BY captured_at, sha",
        (source_id,))


def capture_text(store: Store, source_id: str, sha: str | None) -> str | None:
    """The exact text an event's quote was checked against."""
    if not sha:
        return None
    rows = store.query("SELECT * FROM captures WHERE source_id=? AND sha=?",
                       (source_id, sha))
    if not rows or rows[0].get("withheld"):
        return None                     # not held here: the dataset did not share it
    return zlib.decompress(rows[0].body).decode()


#: How much of a capture a reviewer is shown around a quote (D49f): enough to
#: read the paragraph it sits in, capped so fifty items stay one page.
CONTEXT_AROUND = 600
CONTEXT_MAX = 2400

_DASH_CLASS = "[" + re.escape("-‐‑‒–—―−") + "]"
_SQUOTE_CLASS = "[" + re.escape("'‘’‚′") + "]"
_DQUOTE_CLASS = "[" + re.escape('"“”„″') + "]"


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Where a quote sits in a text, as (start, end) offsets into the text itself.

    `verify_quote` compares normalised strings, which says whether the words are
    there but not where. This finds them as written: exactly, then ignoring case,
    then letting whitespace, dashes and quotation marks differ as they may, and a
    space go missing before punctuation (as `_matchable` allows)."""
    if not text or not quote:
        return None
    i = text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    parts: list[str] = []
    for ch in unicodedata.normalize("NFKC", quote).strip():
        if ch.isspace():
            if parts and parts[-1] != r"\s+":
                parts.append(r"\s+")
        elif ch in "-‐‑‒–—―−":
            parts.append(_DASH_CLASS)
        elif ch in "'‘’‚′":
            parts.append(_SQUOTE_CLASS)
        elif ch in '"“”„″':
            parts.append(_DQUOTE_CLASS)
        elif ch in ",.;:!?)":
            parts.append(r"\s?" + re.escape(ch))
        else:
            parts.append(re.escape(ch))
    if not parts:
        return None
    m = re.search("".join(parts), text, re.IGNORECASE)
    return (m.start(), m.end()) if m else None


def _squash(text: str) -> str:
    """Runs of spaces to one, blank lines to one, so a capture reads as prose."""
    text = re.sub(r"[ \t\f\v\r]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def quote_context(text: str, quote: str | None, *, around: int = CONTEXT_AROUND,
                  cap: int = CONTEXT_MAX) -> dict:
    """The capture around a quote, with the quote's place in it (D49f).

    `text` is the passage, at most `cap` characters; `start`/`end` are the quote's
    offsets in it, or None when it cannot be found (the passage is then the
    capture's opening). `more_before`/`more_after` say whether the capture goes on."""
    span = find_quote(text, quote or "")
    if span is None:
        head = _squash(text[:cap]).strip()
        return {"text": head, "start": None, "end": None, "more_before": False,
                "more_after": len(text) > cap}
    i, j = span
    a, b = max(0, i - around), min(len(text), j + around)
    if b - a > cap:                     # a long quote: keep its opening in view
        b = a + cap
    j = min(j, b)
    before, quoted, after = (_squash(text[a:i]).lstrip(), _squash(text[i:j]),
                             _squash(text[j:b]).rstrip())
    return {"text": before + quoted + after, "start": len(before),
            "end": len(before) + len(quoted), "more_before": a > 0,
            "more_after": b < len(text)}


def withheld_text(store: Store, src: Row) -> bool:
    """Was some reading of this source checked elsewhere and not shared (D47d)?"""
    if src.get("snapshot_sha") and not src.get("snapshot"):
        return True
    return bool(store.query("SELECT 1 FROM captures WHERE source_id=? AND withheld=1 "
                            "LIMIT 1", (src.id,)))


def upsert_source(store: Store, *, url: str, source_type: str,
                  published_at: str | None = None, publisher: str | None = None,
                  text: str | None = None) -> Row:
    """Fetch or create the source row. Re-supplying text fills in a missing snapshot."""
    norm = normalise_url(url)
    existing = store.query("SELECT * FROM sources WHERE url=?", (norm,))
    if existing:
        src = existing[0]
        if text and not src.get("snapshot"):
            blob = zlib.compress(text.encode())
            store.db.execute(
                "UPDATE sources SET snapshot=?, snapshot_sha=? WHERE id=?",
                (blob, text_sha(text), src.id),
            )
            store.commit()
            return store.get("sources", src.id)
        return src

    blob = zlib.compress(text.encode()) if text else None
    sha = hashlib.sha256(text.encode()).hexdigest() if text else None
    src_id = store.insert("sources", {
        "id": new_id("source"),
        "url": norm,
        "url_raw": url,
        "domain": domain_of(url),
        "publisher": publisher,
        "published_at": published_at,
        "source_type": source_type,
        "snapshot": blob,
        "snapshot_sha": sha,
        "created_at": utcnow(),
    })
    return store.get("sources", src_id)


def snapshot_text(src: Row) -> str | None:
    blob = src.get("snapshot")
    return zlib.decompress(blob).decode() if blob else None


def add_event(store: Store, schema_source_types: list[str], *, url: str,
              source_type: str, locator: str, quote: str,
              text: str | None = None, published_at: str | None = None,
              publisher: str | None = None, observed_at: str | None = None,
              changeset_id: str | None = None) -> tuple[Row, bool, list[str]]:
    """Stage an event. Returns (event, reused, warnings).

    Reuse (D15): the same source + locator + near-identical quote returns the
    existing event instead of creating a second one. That is what makes "same
    value, same source -> do nothing" automatic.
    """
    if source_type not in schema_source_types:
        raise SourceError(
            f"unknown source type {source_type!r}. "
            f"Use one of: {', '.join(schema_source_types)}")
    if not quote.strip():
        raise SourceError("an event needs a quote — the exact words from the source")
    if not locator.strip():
        raise SourceError(
            "an event needs a locator (p.76, ¶3, t=12:34, row 12, img 2025-06-01)")

    warnings: list[str] = []
    src = upsert_source(store, url=url, source_type=source_type,
                        published_at=published_at, publisher=publisher, text=text)

    # The quote is checked against the text the reader actually had, and the
    # event remembers WHICH reading that was (D41). Before captures, a second,
    # differing text for a known URL was verified against and then thrown away,
    # so the archive no longer held the words the event quotes.
    capture_sha: str | None = None
    held = captures(store, src.id)
    if text is not None:
        body = text
    else:
        # No text this time: check against what we hold, newest reading first,
        # and bind the event to whichever one actually contains the quote. A
        # page that changed does not invalidate a quote from before it changed.
        body = None
        for capture in reversed(held):
            archived = capture_text(store, src.id, capture.sha)
            body = archived if body is None else body
            if archived and verify_quote(quote, archived):
                body, capture_sha = archived, capture.sha
                break
        if body is None:
            body = snapshot_text(src)

    if body is not None:
        if not verify_quote(quote, body):
            raise SourceError(
                "quote not found in the source text (hard rule 6). Re-read the "
                "source and copy the exact words, or `analects defer --reason unsourced`.")
        locates, found = quote_locates(quote, body)
        if not locates:
            raise SourceError(
                f"{quote.strip()!r} appears {found} times in this source, so it "
                f"does not say where the value came from — a quote that short has "
                f"to point at one passage to be evidence (hard rule 6). Quote the "
                f"span that actually states the value, long enough to be found "
                f"again.")
        verified = True
        if text is not None:
            known = {c.sha for c in held}
            capture_sha = store_capture(store, src.id, text)
            if known and capture_sha not in known:
                warnings.append(
                    f"{normalise_url(url)} already had "
                    f"{len(known)} different capture{'s' if len(known) > 1 else ''}; "
                    f"this reading is kept alongside them. A page that changed is "
                    f"worth knowing about — `analects audit` lists sources that differ "
                    f"between readings.")
    else:
        verified = False
        warnings.append(
            "quote not verified: no source text supplied. Pass --text-file to check it; "
            "unverified claims score lower and are listed under Verify.")

    if locator.strip().lower() in {"page", "p", "para", "section"}:
        warnings.append(f"locator {locator!r} is vague — say which page or paragraph")

    key = quote_key(quote)
    dupes = store.query(
        "SELECT * FROM events WHERE source_id=? AND locator=? AND quote_key=? "
        "AND status!='rejected' ORDER BY created_at LIMIT 1",
        (src.id, locator, key),
    )
    if dupes:
        return dupes[0], True, warnings

    cs_id = changeset_id or store.open_changeset()
    ev_id = store.insert("events", {
        "id": new_id("event"),
        "source_id": src.id,
        "locator": locator,
        "quote": quote,
        "quote_key": key,
        "quote_verified": int(verified),
        "capture_sha": capture_sha,
        "observed_at": observed_at,
        "changeset_id": cs_id,
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return store.get("events", ev_id), False, warnings


# --------------------------------------------------------------- the audit


@dataclass
class SourceAudit:
    """One source, and whether the archive still supports what was written."""

    source: Row
    events: int = 0
    unverified: int = 0                 # written with no text to check against
    captures: list[Row] = field(default_factory=list)
    unsupported: list[Row] = field(default_factory=list)   # quote not in any capture
    #: checked against a reading the dataset did not share, so not held here (D47d)
    withheld: list[Row] = field(default_factory=list)
    #: (event, occurrences) — verified, but the quote could have come from
    #: anywhere in the document (D42). Written before the rule, or imported.
    vague: list[tuple[Row, int]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return len(self.captures) > 1

    def json(self) -> dict:
        return {"source": self.source.url, "events": self.events,
                "unverified": self.unverified, "captures": len(self.captures),
                "unsupported": [e.id for e in self.unsupported],
                "withheld": [e.id for e in self.withheld],
                "vague": [{"event": e.id, "occurrences": n} for e, n in self.vague]}


def audit_sources(store: Store, source: str | None = None) -> list[SourceAudit]:
    """Re-run hard rule 6 over everything already written.

    The point of an archive is that it can be asked again later. This asks:
    for every event we hold, are the words it quotes still in a capture of the
    source it cites? A `no` means the evidence cannot be produced on demand —
    which is the same as not having it (D41b).
    """
    out: list[SourceAudit] = []
    if source:
        rows = store.query("SELECT * FROM sources WHERE url=?",
                           (normalise_url(source),))
        if not rows:
            raise SourceError(f"no source stored for {normalise_url(source)}")
    else:
        rows = store.query("SELECT * FROM sources ORDER BY created_at")
    for src in rows:
        audit = SourceAudit(source=src, captures=captures(store, src.id))
        bodies = {c.sha: capture_text(store, src.id, c.sha)
                  for c in audit.captures}
        withheld = withheld_text(store, src)
        legacy = snapshot_text(src)
        if legacy is not None:
            bodies.setdefault(src.get("snapshot_sha") or "snapshot", legacy)
        for ev in store.query(
                "SELECT * FROM events WHERE source_id=? AND status!='rejected'",
                (src.id,)):
            audit.events += 1
            if not ev.quote_verified:
                audit.unverified += 1
                continue
            holding = [body for body in bodies.values()
                       if body and verify_quote(ev.quote, body)]
            if not holding and withheld:
                audit.withheld.append(ev)
                continue
            if not holding:
                audit.unsupported.append(ev)
                continue
            # It is there — but does it point anywhere? Judged against the
            # reading that holds it, at its best (fewest occurrences).
            best = min((occurrences(ev.quote, body) for body in holding),
                       default=0)
            if not quote_locates(ev.quote, holding[0])[0]:
                audit.vague.append((ev, best))
        out.append(audit)
    return out


def render_audit(audits: list[SourceAudit]) -> str:
    events = sum(a.events for a in audits)
    unsupported = [a for a in audits if a.unsupported]
    changed = [a for a in audits if a.changed]
    lines = [f"{len(audits)} source{'s' if len(audits) != 1 else ''}, "
             f"{events} event{'s' if events != 1 else ''}"]

    if unsupported:
        lines.append("")
        lines.append("  CANNOT BE PRODUCED — the quote is in no capture we hold:")
        for audit in unsupported:
            lines.append(f"    {audit.source.url}")
            for ev in audit.unsupported:
                lines.append(f"      {ev.locator}  {as_quote(ev.quote)}")
        lines.append("    Re-capture the source and pass it with --text-file, or "
                     "retract what rests on these.")

    if changed:
        lines.append("")
        lines.append("  read more than once, and the readings differ:")
        for audit in changed:
            sizes = ", ".join(f"{c.chars:,} chars" for c in audit.captures)
            lines.append(f"    {audit.source.url}")
            lines.append(f"      {len(audit.captures)} captures ({sizes}) — "
                         f"a page that changed, or one document queried twice. "
                         f"Every capture is kept.")

    vague = [a for a in audits if a.vague]
    if vague:
        lines.append("")
        lines.append("  DOES NOT LOCATE — the quote could have come from "
                     "anywhere in the document:")
        for audit in vague:
            lines.append(f"    {audit.source.url}")
            for ev, found in audit.vague:
                lines.append(f"      {ev.locator}  {as_quote(ev.quote)} "
                             f"— appears {found} times")
        lines.append("    These were written before the rule that refuses them. "
                     "Re-quote the span that states the value.")

    withheld = [a for a in audits if a.withheld]
    if withheld:
        n = sum(len(a.withheld) for a in withheld)
        lines.append("")
        lines.append(f"  NOT HELD HERE — {n} quote{'s were' if n != 1 else ' was'} checked "
                     f"against a reading the dataset did not share:")
        for audit in withheld:
            lines.append(f"    {audit.source.url}  ({len(audit.withheld)})")
        lines.append("    Not a failure: the source may not be redistributed. To re-check, "
                     "fetch the page or pass it with --text-file; a matching reading "
                     "fills the capture in (D47d).")

    unverified = sum(a.unverified for a in audits)
    if unverified:
        lines.append("")
        lines.append(f"  {unverified} event{'s' if unverified != 1 else ''} were "
                     f"written with no text to check against, so there is nothing "
                     f"to re-check. They already score lower and sit under Verify.")

    # Say the good news whenever it is true, not only when there is nothing else
    # to say: a source read twice is information, and must not hide the verdict.
    if not unsupported and not vague:
        held_back = sum(len(a.withheld) for a in audits)
        checked = events - unverified - held_back
        where = "a capture we hold" if held_back else "a capture of its source"
        if held_back and not checked:
            lines.insert(1, "  nothing to re-check here: every checked quote rests on a "
                            "reading the dataset did not share")
        else:
            lines.insert(1, f"  every quote is still present in {where}, "
                            f"and every one of them points at a passage"
                            + (f" ({checked} checked)" if unverified or held_back else ""))
    return "\n".join(lines)


def as_quote(text: str, width: int = 60) -> str:
    text = " ".join(str(text or "").split())
    return repr(text if len(text) <= width else text[:width].rstrip() + "…")


def with_source_types(shape: dict, schema: Schema) -> dict:
    """The shape with its documents' `source_type` naming the types analects accepts.

    A placeholder ending in "…" invited researchers to invent types
    ("company_document", "registry"), which `check` then refused, page and all.
    """
    out = json.loads(json.dumps(shape))
    for doc in out.get("documents") or []:
        doc["source_type"] = "<one of: " + " | ".join(schema.source_types) + ">"
    return out
