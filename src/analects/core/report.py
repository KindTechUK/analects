"""A research report, checked before it is recorded and accounted for after (D56).

A research run comes back as a report: prose, with the URLs of the pages it
rests on and, where the researcher could, the words it quotes (D55). Turning it
into claims is the recorder's work — analects never reads with a model (D16). What the
engine can do is the bookkeeping that makes that work checkable:

- `prepare_report` reads every page the report cites, once, and saves it; checks
  every quotation in the report against the pages cited beside it; lists which
  of the scope's members each page names; and writes a results skeleton, one
  document per page read, for the recorder to fill in;
- `account` says, when the results are recorded, where each cited URL went — a
  document, a candidate, a lead, a note, or deliberately skipped — and which
  went nowhere. Those become leads rather than disappearing (`sweep_record`).

A report's quote that is not on the page it cites is not an error in analects: it says
how far that report can be trusted, before anyone quotes from it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..packs.loader import Schema
from .config import Config, load_config
from .sources import domain_of, normalise_text, normalise_url, verify_quote
from .store import Store

#: A URL in running text. Markdown links are found first so their closing
#: bracket is not taken as part of the address.
MD_LINK = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
BARE = re.compile(r"https?://[^\s<>\"'`\]\[)(]+(?:\([^\s)]*\)[^\s<>\"'`\]\[)(]*)*")
TRAILING = ".,;:!?'\"»”’*_"
#: A quotation worth checking: long enough to say something, in straight or
#: curly double quotes. Single quotes are apostrophes too often to trust.
QUOTE = re.compile(r"“([^”\n]*)”|\"([^\"\n]*)\"")
MIN_QUOTE = 20
#: The pieces of a quotation the researcher shortened with an ellipsis: each
#: must be on the page, and pieces this short say nothing on their own.
ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.)\s*")
MIN_PIECE = 6
#: A page that needs a browser to render comes back as a shell: a title and
#: "Loading…", or a line asking for JavaScript. Short real pages (a notice, a
#: register entry) are kept; a shell is almost nothing, or says what it is.
SHELL_CHARS = 80
SHELL_WORDS = re.compile(r"\b(loading|enable javascript|javascript is (?:required|disabled)|"
                         r"please wait)\b", re.I)


def _shell(body: str) -> bool:
    body = body.strip()
    return len(body) < SHELL_CHARS or (len(body) < 400 and bool(SHELL_WORDS.search(body)))
MIN_NAME = 4
SOURCE_TYPE_HINT = "<press_release | official_record | reporting | management_statement | aggregator | …>"


class ReportError(ValueError):
    pass


@dataclass
class Cited:
    url: str
    key: str          # the normalised URL: what makes two citations one page
    line: str         # the report's line it sits on, for a person to read


def _clean(url: str) -> str:
    url = url.rstrip(TRAILING)
    # an unbalanced closing paren is the prose's, not the address's
    while url.endswith(")") and url.count("(") < url.count(")"):
        url = url[:-1].rstrip(TRAILING)
    return url


def _urls_in(text: str) -> list[str]:
    found = [m.group(1) for m in MD_LINK.finditer(text)]
    rest = MD_LINK.sub(" ", text)
    found += [m.group(0) for m in BARE.finditer(rest)]
    return [u for u in (_clean(u) for u in found) if "." in u.split("//", 1)[-1]]


def report_urls(text: str) -> list[Cited]:
    """Every URL a report cites, once each, in the order it first appears."""
    out: list[Cited] = []
    seen: set[str] = set()
    for line in text.splitlines():
        for url in _urls_in(line):
            key = normalise_url(url)
            if key in seen:
                continue
            seen.add(key)
            out.append(Cited(url, key, " ".join(line.strip(" -*#>").split())))
    return out


def _units(text: str) -> list[tuple[str, str]]:
    """(unit, paragraph) pairs: a unit is a line, joined with the lines that
    continue it (a wrapped bullet); a paragraph is what blank lines separate."""
    out = []
    for para in re.split(r"\n\s*\n", text):
        units: list[str] = []
        for line in para.splitlines():
            starts = re.match(r"\s*([-*+]|\d+[.)]|#+)\s", line) or not units
            if starts or not line.startswith((" ", "\t")):
                units.append(line)
            else:
                units[-1] += " " + line.strip()
        out += [(u, para) for u in units]
    return out


def report_quotes(text: str) -> list[dict]:
    """Each quotation in the report, with the pages cited within its reach: its
    own line or bullet, else its paragraph."""
    out = []
    for unit, para in _units(text):
        # quotes are taken in pairs, so a short one ("cancelled") is consumed
        # whole and its closing mark never opens the next
        for m in QUOTE.finditer(unit):
            quote = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
            if len(quote) < MIN_QUOTE:
                continue
            near = _urls_in(unit) or _urls_in(para)
            out.append({"quote": quote, "urls": near,
                        "line": " ".join(unit.strip(" -*#>").split())})
    return out


def quote_on(quote: str, page: str) -> bool:
    """Is the report's quotation on the page? Its closing punctuation is the
    report's, and each piece around an ellipsis must be there."""
    pieces = [p.strip(" .,;:!?") for p in ELLIPSIS.split(quote)]
    pieces = [p for p in pieces if len(p) >= MIN_PIECE] or [quote.strip(" .,;:!?")]
    return all(verify_quote(p, page) for p in pieces)


def _member_names(store: Store, schema: Schema, ids: list[str]) -> dict[str, list[str]]:
    """Each member's names and aliases, for finding them on a page."""
    from .relations import entity_label
    out: dict[str, list[str]] = {}
    for eid in ids:
        row = store.get("entities", eid)
        fields = schema.name_fields(row.type) if row else ["name"]
        marks = ",".join("?" for _ in fields)
        names = [r[0] for r in store.db.execute(
            f"SELECT DISTINCT json_extract(value,'$.value') FROM claims WHERE entity_id=? "
            f"AND property IN ({marks}) AND status='merged'", (eid, *fields))
            if isinstance(r[0], str) and len(r[0]) >= MIN_NAME]
        out[entity_label(store, eid, schema)] = names
    return out


def prepare_report(store: Store, schema: Schema, scope: str, text: str, *,
                   report_file: str | None = None, out: Path | None = None,
                   cfg: Config | None = None) -> dict[str, Any]:
    """Read every page a report cites and say what the recorder has to work with.

    Writes nothing to the graph. With `out`, each page read is saved under
    `out/pages/` and a results skeleton is written to `out/results.json`.
    """
    from .fetch import RECORD, fetch_allowed
    from .scopes import scope_members
    cfg = cfg or load_config()
    if not fetch_allowed(cfg, RECORD):
        raise ReportError("checking a report reads the pages it cites, and fetching is "
                          "off: set `fetch: record` in analects.yaml (it fetches only while a "
                          "report is checked or recorded)")
    cited = report_urls(text)
    if not cited:
        raise ReportError("the report cites no URL: every fact in it needs the page it "
                          "rests on")
    members, _ = scope_members(store, schema, scope, cfg=cfg)
    names = _member_names(store, schema, members)
    if out:
        (out / "pages").mkdir(parents=True, exist_ok=True)

    from .polite import Unread, Visit
    visit = Visit(store, cfg)
    pages = []
    for n, c in enumerate(cited, 1):
        page: dict[str, Any] = {"n": n, "url": c.url, "line": c.line}
        # the same manners as an importer (D58): a council that refused, or has
        # been asked enough today, is not asked again
        why = visit.refusal(c.url)
        if why:
            page.update(read=False, why=why)
            pages.append(page)
            continue
        _open_listing(store, c.url, cfg, visit)
        try:
            body = visit.ask(c.url, raw=False, logged=True)
        except Unread as exc:
            page.update(read=False, why=str(exc).split(". ")[0])
            pages.append(page)
            continue
        if _shell(body):
            page.update(read=False, why=f"only {len(body.strip())} characters came back: "
                                        "the page needs a browser to render")
            pages.append(page)
            continue
        low = normalise_text(body)
        page.update(read=True, chars=len(body), text=body,
                    names=[m for m, ns in names.items()
                           if any(normalise_text(x) in low for x in ns)])
        if out:
            f = out / "pages" / f"{n:02d}-{domain_of(c.url)}.txt"
            f.write_text(body)
            page["text_file"] = str(f.resolve())
        pages.append(page)

    by_key = {normalise_url(p["url"]): p for p in pages}
    quotes = []
    for q in report_quotes(text):
        read = [by_key[normalise_url(u)] for u in q["urls"]
                if by_key.get(normalise_url(u), {}).get("read")]
        on = next((p["url"] for p in read if quote_on(q["quote"], p["text"])), None)
        # "not found" only when every page it cites was read: one that could not
        # be read may be the page that says it
        unread = [u for u in q["urls"] if not by_key.get(normalise_url(u), {}).get("read")]
        status = "found" if on else ("no_page" if unread or not read else "not_found")
        quotes.append({**q, "status": status, "on": on})

    skeleton = {
        "researcher": "<the agent that ran the research>",
        "report_file": report_file,
        "checked": [],
        "candidates": [],
        "documents": [{"url": p["url"], "source_type": SOURCE_TYPE_HINT,
                       "published_at": "<YYYY-MM-DD, as the page says>",
                       **({"text_file": p["text_file"]} if p.get("text_file") else {}),
                       "mentions": []}
                      for p in pages if p["read"]],
        # a page that could not be read is kept as a lead unless the recorder
        # makes it a search that came up empty (`outcomes`) instead
        "leads": [{"text": f"could not read {p['url']} ({p['why']}); the report cites it "
                           f"for: {p['line']}", "url": p["url"]}
                  for p in pages if not p["read"]],
        "outcomes": [],
        "skipped": [],
        "lessons": [],
        # what the run used, from its WHAT I USED line or the tool's own log
        # (`analects usage read`), one entry per model in the shape `analects sweep brief`
        # gives; "known": "unknown" when the tool shows none. Left empty, the
        # sweep is recorded as not saying (D60)
        "run": {"usage": []},
    }
    if out:
        (out / "results.json").write_text(json.dumps(skeleton, indent=1, ensure_ascii=False))
    return {"scope": scope, "report_file": report_file, "out": str(out) if out else None,
            "pages": pages, "quotes": quotes, "skeleton": skeleton,
            "counts": {"urls": len(pages), "read": sum(p["read"] for p in pages),
                       "unread": sum(not p["read"] for p in pages),
                       **{s: sum(q["status"] == s for q in quotes)
                          for s in ("found", "not_found", "no_page")}}}


#: An Idox portal's document link: it opens only in the session that listed it.
IDOX_FILE = re.compile(r"/files/[0-9A-F]{32}/", re.I)


def _open_listing(store: Store, url: str, cfg: Config, visit) -> None:
    """Before a council document, open the documents tab that listed it, as a
    person would: the portal hands the file only to that session (D58). The
    tab is named in the lead the importer left for the document."""
    from .polite import Unread
    if not IDOX_FILE.search(url):
        return
    rows = store.query("SELECT text FROM deferred WHERE source_url=? AND text LIKE "
                       "'%open it from http%' LIMIT 1", (url,))
    listing = re.search(r"open it from (\S+)", rows[0].text) if rows else None
    if not listing:
        return
    try:
        visit.ask(listing.group(1), raw=True, logged=True)
    except Unread:
        pass                        # the document is then asked for, and says why


def render_prepared(r: dict) -> str:
    c = r["counts"]
    lines = [f"report: {c['urls']} URL(s) cited — {c['read']} read, "
             f"{c['unread']} could not be read",
             f"quotes: {c['found']} found on their cited page, {c['not_found']} not found, "
             f"{c['no_page']} with no page to check against"]
    for p in r["pages"]:
        if p["read"]:
            lines.append(f"  {p['n']:>2}. {p['url']}  ({p['chars']:,} chars)"
                         + (f" — names {', '.join(p['names'])}" if p["names"] else ""))
        else:
            lines.append(f"  {p['n']:>2}. {p['url']}  NOT READ: {p['why']}")
    bad = [q for q in r["quotes"] if q["status"] == "not_found"]
    if bad:
        lines.append("\nnot on the page they cite — do not quote these; make them leads, or "
                     "find the words the page does say:")
        for q in bad:
            lines.append(f"  “{q['quote']}” — {', '.join(q['urls'])}")
    unchecked = [q for q in r["quotes"] if q["status"] == "no_page"]
    if unchecked:
        lines.append(f"\nno page read to check against: {len(unchecked)} quote(s)"
                     + "".join(f"\n  “{q['quote'][:90]}”" for q in unchecked[:5])
                     + (f"\n  (+{len(unchecked) - 5} more)" if len(unchecked) > 5 else ""))
    if r.get("out"):
        lines += ["", f"pages saved in {r['out']}/pages; fill in the mentions in "
                      f"{r['out']}/results.json, then "
                      f"`analects sweep record {r['scope']} --results {r['out']}/results.json`"]
    return "\n".join(lines)


# --------------------------------------------------------------- accounting


def _keys_in(text: str | None) -> set[str]:
    return {normalise_url(u) for u in _urls_in(text or "")}


def account(results: dict, report: str) -> dict[str, Any]:
    """Where each URL the report cites went in the results. The first place that
    holds it counts: a document, a candidate, a lead, a skip, then a note."""
    places = [
        ("documents", {normalise_url(d["url"]) for d in results.get("documents") or []
                       if d.get("url")}),
        ("candidates", {normalise_url(c["url"]) for c in results.get("candidates") or []
                        if c.get("url")}),
        ("leads", {k for l in results.get("leads") or []
                   for k in ({normalise_url(l["url"])} if l.get("url") else set())
                   | _keys_in(l.get("text"))}),
        ("skipped", {normalise_url(s["url"]) for s in results.get("skipped") or []
                     if s.get("url")}),
        ("notes", {k for x in (results.get("outcomes") or []) + (results.get("checked") or [])
                   for k in _keys_in(x.get("note"))}),
    ]
    tally = {name: 0 for name, _ in places}
    left = []
    for c in report_urls(report):
        where = next((name for name, keys in places if c.key in keys), None)
        if where:
            tally[where] += 1
        else:
            left.append({"url": c.url, "line": c.line})
    return {"urls": sum(tally.values()) + len(left), **tally, "left_over": left}


def render_account(a: dict) -> str:
    one = {"documents": "document", "candidates": "candidate", "leads": "lead",
           "skipped": "skipped", "notes": "note"}
    parts = [f"{a[k]} {one[k] if a[k] == 1 else k}" for k in one if a.get(k)]
    return (f"report: {a['urls']} URL(s) cited — " + (", ".join(parts) or "none recorded")
            + f", {len(a['left_over'])} left over"
            + (" (kept as leads, so the next run follows them)" if a["left_over"] else ""))
