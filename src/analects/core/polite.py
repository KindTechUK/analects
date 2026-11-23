"""Reading someone else's server as a guest (D58).

Slice 32 read about 190 council pages, and over two days of fixing the importer
read them again four or five times. Three councils then refused this machine
outright. Nothing the importer did was fast, but it had no memory: every run
began as if it had never asked. This is that memory, in the `reads` table.

- **A page read recently is not read again.** Within `refresh_hours` (20 by
  default) of a good reading, the reading already kept is used instead, and
  dated by when it was read, not by today. `--refresh` reads it anyway.
- **One server is asked for at most `daily_pages` pages a day** (60 by
  default), counting every request, answered or not. Past that the run says
  "come back tomorrow" for that server and carries on with the others.
- **A server that refuses is left alone.** A refusal (anything but a missing
  page) stops this run asking that server, and the next run within
  `refresh_hours` does not ask it either. After that it is asked once more.
  A server that says when to come back (`Retry-After`) is taken at its word:
  waited out in the run when it is a few minutes, else asked again then. One
  that only did not answer in time is slow, not refusing, and is asked again
  after an hour (D66).

A server is the address a host resolves to, not its name: six councils'
portals sit behind one Idox front door, and when it refused this machine it
refused all six at once. Asking the other five after the first said no is the
same discourtesy under different names.
- **Requests to one host are spaced** by its pause (3 s, more for a host that
  has said it wants more).

Both settings live under `fetch:` in analects.yaml: `fetch: {mode: record,
refresh_hours: 20, daily_pages: 60}`. A replayed run (the tests, the goldens)
keeps the same log, so the rules are tested, but never sleeps.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

from ..ids import new_id
from .config import Config
from .sources import normalise_url
from .store import Store, utcnow

REFRESH_HOURS = 20
#: A server that did not answer in time is asked again after this many hours.
TIMEOUT_HOURS = 1
#: A server asking for a wait no longer than this, in seconds, is waited out
#: in the run; a longer one ends the run's asking until then.
WAIT_IN_RUN = 300
#: How a server's own word on when to come back is kept in the read log.
ASKS = re.compile(r"asks to be asked again in (\d+) s")
DAILY_PAGES = 60
PAUSE_SECONDS = 3.0
#: Hosts that refuse requests closer together than this (HTTP 429), in seconds.
SLOW_HOSTS = {"eplanning.northlanarkshire.gov.uk": 8.5}
#: An API built to be asked often, with its own published limit: its pause and
#: its daily cap replace the portals' (D61). Companies House allows 600
#: requests in five minutes; a 0.6 s pause stays under it on its own.
HOST_LIMITS = {"api.company-information.service.gov.uk": {"pause": 0.6, "daily": 2000},
               # The Scottish Parliament publishes whole datasets, not pages: a
               # year of divisions is 26 MB and every motion ever lodged 111 MB.
               # Each is asked for once, and only the rows read are kept (D62).
               "data.parliament.scot": {"pause": 2.0, "daily": 40,
                                        "max_bytes": 150_000_000, "timeout": 180},
               # MapIt answers 50 lookups without a key (its x-quota-limit)
               "mapit.mysociety.org": {"pause": 2.0, "daily": 40},
               # Democracy Club asks unauthenticated callers for 10 a minute
               "candidates.democracyclub.org.uk": {"pause": 6.5, "daily": 200},
               # PlanIt says its API is rate-limited, and a search's pages are
               # up to a megabyte each (D64). At one every six seconds it asked
               # for a 211 s wait after about a dozen, then refused: one every
               # thirty stays under it (D66b)
               "www.planit.org.uk": {"pause": 30.0, "daily": 80},
               # one API serves every council on Agile Applications
               "planningapi.agileapplications.co.uk": {"pause": 3.0, "daily": 60},
               # the national casework services: a case is one page
               "acp.planninginspectorate.gov.uk": {"pause": 3.0, "daily": 60},
               "appeal-planning-decision.service.gov.uk": {"pause": 3.0, "daily": 60},
               "national-infrastructure-consenting.planninginspectorate.gov.uk":
                   {"pause": 3.0, "daily": 60},
               "planningcasework.service.gov.wales": {"pause": 3.0, "daily": 60}}


def host_limit(url: str, key: str, default=None):
    """One host's own limit, where it has one."""
    return HOST_LIMITS.get(urlsplit(url).netloc, {}).get(key, default)


def _setting(cfg: Config | None, key: str, default: int) -> int:
    block = cfg.data.get("fetch") if cfg is not None else None
    if isinstance(block, dict) and block.get(key) is not None:
        return int(block[key])
    return default


def _before(hours: float) -> str:
    now = datetime.fromisoformat(utcnow().replace("Z", "+00:00"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


_SERVERS: dict[str, str] = {}


def server_of(host: str, replaying: bool = False) -> str:
    """The address a host resolves to; the host itself when replaying, or when
    it does not resolve (then it is asked, and refuses for itself)."""
    if replaying:
        return host
    if host not in _SERVERS:
        import socket
        try:
            _SERVERS[host] = socket.gethostbyname(host)
        except OSError:
            _SERVERS[host] = host
    return _SERVERS[host]


def timed_out(why: str | None) -> bool:
    """A server that did not answer in time: slow, not refusing."""
    return bool(why) and "timed out" in why and not re.search(r"returned \d{3}", why)


def held_until(why: str | None, read_at: str, hours: float) -> datetime:
    """When a server that refused at `read_at` may be asked again: when it said,
    an hour after a timeout, else `hours` after."""
    at = datetime.fromisoformat(read_at.replace("Z", "+00:00"))
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    asked = ASKS.search(why or "")
    if asked:
        return at + timedelta(seconds=int(asked.group(1)))
    return at + timedelta(hours=TIMEOUT_HOURS if timed_out(why) else hours)


def _now() -> datetime:
    now = datetime.fromisoformat(utcnow().replace("Z", "+00:00"))
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def refused(why: str | None) -> bool:
    """Did the server refuse? A connection it dropped, or an HTTP error other
    than a missing page. A page it answered with nothing usable in it (a
    scanned PDF, a page too large) was answered: the server was polite."""
    import re
    if not why:
        return False
    m = re.search(r"returned (\d{3})", why)
    if m:
        return m.group(1) not in ("404", "410")
    # this machine offline, or its own resolver failing: no server was asked,
    # so none refused, and none is left alone for it
    if re.search(r"nodename nor servname|Name or service not known|Temporary failure in "
                 r"name resolution|Network is unreachable|No route to host|getaddrinfo",
                 why):
        return False
    return "could not fetch" in why or "EOF" in why or "timed out" in why


#: What is kept of a page with nothing on it to read. Earlier readers wrote
#: their own words for it, and a reading kept by any of them still reads as empty.
NOTHING = "(nothing to read)"
_NOTHINGS = {NOTHING, "(nothing on this page to read)", "(no areas)"}


def rows_text(rows: list[tuple[str, str]], empty: str = NOTHING) -> str:
    """What is kept and captured of a page: the rows read, one per line — never
    the page (D57)."""
    return "\n".join(f"{k}: {v}" for k, v in rows) or empty


def text_rows(text: str | None) -> list[tuple[str, str]]:
    """The rows back from what was kept: a reading reused, not read again."""
    if not text or text.strip() in _NOTHINGS:
        return []
    return [tuple(line.split(": ", 1)) for line in text.splitlines()  # type: ignore[misc]
            if ": " in line]


def today() -> str:
    return utcnow()[:10]


class Unread(Exception):
    """A page this run did not read, and why."""


class Visit:
    """One run's reading of other people's servers.

    `read` is the whole courtesy in one call — a reading kept within the window
    is reused, a server that refused or has had its day's pages is not asked,
    requests to one server are spaced, and what was read is logged with only the
    rows kept — so no importer writes it again (D63)."""

    def __init__(self, store: Store, cfg: Config | None = None, *, refresh: bool = False,
                 replaying: bool | None = None):
        if replaying is None:
            from .fetch import READER
            replaying = READER is not None
        self.store, self.cfg, self.refresh, self.replaying = store, cfg, refresh, replaying
        self.hours = _setting(cfg, "refresh_hours", REFRESH_HOURS)
        self.daily = _setting(cfg, "daily_pages", DAILY_PAGES)
        self.refused: dict[str, str] = {}          # host -> why, this run
        self.last: dict[str, float] = {}
        self.reused = 0
        self.unread: list[str] = []                # "url: why", for the report
        self._asked: dict[tuple, Any] = {}         # one reading of a page per run

    # ------------------------------------------------------------ memory

    def kept(self, url: str, sig: str | None = None) -> tuple[Any, str] | None:
        """What was kept of a good reading of this page within the window, and
        the day it was read — or None, and it is read again. A reading kept for
        another question (`sig`, a filter over a whole dataset) is not this one's,
        and is not counted as reused."""
        if self.refresh:
            return None
        rows = self.store.query("SELECT kept, read_at FROM reads WHERE url=? AND ok=1 "
                                "AND kept IS NOT NULL AND read_at>=? "
                                "ORDER BY read_at DESC LIMIT 1",
                                (normalise_url(url), _before(self.hours)))
        if not rows:
            return None
        kept: Any = rows[0].kept
        if sig is not None:
            try:
                got = json.loads(kept)
            except ValueError:
                return None
            if not isinstance(got, dict) or got.get("filter", "") != sig:
                return None
            kept = got["rows"]
        self.reused += 1
        return kept, rows[0].read_at[:10]

    def _server(self, url: str) -> tuple[str, str]:
        host = urlsplit(url).netloc
        return host, server_of(host, self.replaying)

    def refusal(self, url: str) -> str | None:
        """Why this page is not to be asked for now, if it is not."""
        host, server = self._server(url)
        if server in self.refused:
            return f"{host} refused earlier in this run ({self.refused[server]})"
        if not self.refresh:
            last = self.store.query(
                "SELECT host, ok, why, read_at FROM reads WHERE server=? AND read_at>=? "
                "ORDER BY read_at DESC LIMIT 1", (server, _before(self.hours)))
            if last and not last[0].ok and refused(last[0].why):
                until = held_until(last[0].why, last[0].read_at, self.hours)
                if _now() < until:
                    self.refused[server] = last[0].why
                    via = ("" if last[0].host == host
                           else f" (as {last[0].host}, the same server)")
                    at = last[0].read_at[:16]
                    if ASKS.search(last[0].why or ""):
                        return (f"{host} asked at {at}{via} to be left until "
                                f"{until:%Y-%m-%d %H:%M} UTC; it is asked again then")
                    if timed_out(last[0].why):
                        return (f"{host} did not answer in time at {at}{via}; it is asked "
                                f"again {TIMEOUT_HOURS} hour after that, not before")
                    return (f"{host} refused at {at}{via}; it is asked again "
                            f"{self.hours} hours after that, not before")
        today = utcnow()[:10]
        n = self.store.query("SELECT COUNT(*) AS n FROM reads WHERE server=? AND read_at>=?",
                             (server, today))[0].n
        daily = host_limit(url, "daily", self.daily)
        if n >= daily:
            return (f"{host}'s server has been asked for {n} pages today, the most "
                    + (f"its own limit allows ({daily})" if host in HOST_LIMITS else
                       f"analects.yaml allows (fetch: daily_pages: {daily})")
                    + ": come back tomorrow")
        return None

    # ------------------------------------------------------------ asking

    def wait(self, url: str) -> None:
        if self.replaying:
            return
        host, server = self._server(url)
        pause = host_limit(url, "pause") or SLOW_HOSTS.get(host, PAUSE_SECONDS)
        if server not in self.last:
            # a server asked by an earlier run keeps its pace too: one `analects read`
            # after another is two runs, not one long one (D64c)
            prior = self.store.query("SELECT read_at FROM reads WHERE server=? "
                                     "ORDER BY read_at DESC LIMIT 1", (server,))
            if prior:
                at = datetime.fromisoformat(prior[0].read_at.replace("Z", "+00:00"))
                self.last[server] = at.timestamp()
        wait = pause - (time.time() - self.last.get(server, 0.0))
        if wait > 0 and server in self.last:
            time.sleep(wait)
        self.last[server] = time.time()

    def ask(self, url: str, *, raw: bool = True, log_missing: bool = True,
            logged: bool = False, session=None) -> str:
        """Ask a server for a page, as a guest: not when it has refused or had its
        day's pages, never sooner than its pause, and once more after a 429. A
        failure is logged; a success too when `logged`, for a caller that keeps
        nothing of the page."""
        from .fetch import RECORD, FetchError, fetch
        why = self.refusal(url)
        if why:
            raise Unread(why)
        self.wait(url)
        for attempt in (1, 2):
            try:
                body = fetch(url, self.cfg, purpose=RECORD, raw=raw, session=session)
                if logged:
                    self.log(url, ok=True)
                return body
            except FetchError as exc:
                asked = ASKS.search(str(exc))
                wait = int(asked.group(1)) if asked else 30
                if attempt == 1 and "returned 429" in str(exc) and not self.replaying \
                        and wait <= WAIT_IN_RUN:
                    # asked to slow down: that request counts, and is waited out
                    # once, as long as the server asked (D66)
                    self.log(url, ok=True, why=f"429: waited {wait} s and asked once more")
                    time.sleep(wait)
                    continue
                if log_missing or not re.search(r"returned (404|410)", str(exc)):
                    self.log(url, ok=False, why=str(exc)[:300])
                raise Unread(str(exc)) from exc
        raise Unread("unreachable")                       # pragma: no cover

    def read(self, url: str, reduce: Callable[[Any], list], *, parse: str = "text",
             keep: str = "rows", sig: str | None = None, raw: bool = True,
             next_page: Callable[[Any], str | None] | None = None, pages: int = 5,
             missing: str = "unread", empty: str = NOTHING,
             fatal: tuple[str, ...] = ()) -> tuple[list, str] | None:
        """A page reduced to the rows a reader reads, and the day they were read:
        from a reading kept within the window, or read now and logged with only
        those rows kept — or None, and the page is noted in `unread`.

        `parse` is "text" or "json"; `keep` is "rows" (rows as text), "json" (a
        whole dataset's filtered rows, with `sig` saying which filter), or None
        (read and never kept: a minute that names people). `next_page` follows a
        listing; `missing="empty"` reads a missing page as a page with nothing on
        it. A status in `fatal` ("401") is raised as a FetchError, for the reader
        to say what is wrong."""
        memo = (url, keep, sig)
        if memo in self._asked:
            return self._asked[memo]
        got = self._read(url, reduce, parse=parse, keep=keep, sig=sig, raw=raw,
                         next_page=next_page, pages=pages, missing=missing, empty=empty,
                         fatal=fatal)
        self._asked[memo] = got
        return got

    def _read(self, url, reduce, *, parse, keep, sig, raw, next_page, pages, missing,
              empty, fatal):
        from .fetch import FetchError
        if keep is not None:
            kept = self.kept(url, sig if keep == "json" else None)
            if kept:
                return (kept[0] if keep == "json" else text_rows(kept[0])), kept[1]
        rows: list = []
        page: str | None = url
        for n in range(pages if next_page else 1):
            if page is None:
                break
            try:
                body = self.ask(page, raw=raw, log_missing=missing != "empty")
            except Unread as exc:
                if missing == "empty" and re.search(r"returned (404|410)", str(exc)):
                    # no such record: nothing to read, and remembered as such
                    self.log(url, ok=True, kept=empty if keep == "rows" else None)
                    return [], today()
                if any(f"returned {code}" in str(exc) for code in fatal):
                    raise FetchError(str(exc)) from exc
                self.unread.append(f"{page}: {exc}")
                return None
            try:
                body = json.loads(body) if parse == "json" else body
                rows += reduce(body)
            except (ValueError, AttributeError, TypeError):
                pass                              # answered, with nothing usable in it
            nxt = next_page(body) if next_page and isinstance(body, dict) else None
            if n and page != url:
                self.log(page, ok=True)           # every page of a listing, once
            page = nxt.replace("http://", "https://", 1) if nxt else None
        if page is not None:
            self.unread.append(f"{url}: the listing ran past {pages} pages and was cut there")
        kept_as = (None if keep is None else
                   json.dumps({"filter": sig or "", "rows": rows}, ensure_ascii=False)
                   if keep == "json" else rows_text(rows, empty))
        self.log(url, ok=True, kept=kept_as)
        return rows, today()

    def log(self, url: str, *, ok: bool, kept: str | None = None,
            why: str | None = None) -> str:
        """Note a request. `kept` is what the reader kept of the page — the rows
        it reads, already reduced — so the page need not be asked for again."""
        host, server = self._server(url)
        if not ok and not refused(why):
            ok = True                   # answered, with nothing usable in it
        if not ok:
            self.refused[server] = (why or "refused")[:120]
        return self.store.insert("reads", {
            "id": new_id("read"), "url": normalise_url(url), "host": host,
            "server": server, "ok": 1 if ok else 0, "kept": kept, "why": why,
            "read_at": utcnow()})


def read_page(store: Store, cfg: Config, url: str,
              via: str | None = None) -> dict[str, Any]:
    """A page's text and the links on it, read as a person's browser would and no
    further (D64c): the page that lists it first when `via` names one, in the same
    cookie session, at the servers' pace, each read logged. The links are how a
    researcher finds the document a listing points to. Raises Unread."""
    from urllib.parse import quote, urljoin
    from .fetch import RECORD, fetch_allowed, to_text
    if not fetch_allowed(cfg, RECORD):
        raise Unread("fetching is off: set `fetch: record` (or `fetch: on`) in analects.yaml "
                     "to let analects read pages, or open the page yourself and save its text")
    from .fetch import Session
    visit, session = Visit(store, cfg), Session()     # this reading's own browser
    if via:
        visit.ask(via, raw=False, logged=True, session=session)
    body = visit.ask(url, raw=True, logged=True, session=session)
    # a PDF comes back as its text already, and "< 50 MW" in it is not markup
    kind = session.kind.get(url)
    # markup is stripped only from a page that says it is HTML: "< 50 MW" in a PDF
    # or a plain-text notice is the source's own words
    page_is_html = url not in session.pdf and (
        kind in ("text/html", "application/xhtml+xml") if kind else "<" in body)
    base = session.landed.get(url, url)
    links: list[str] = []
    if page_is_html:
        found = _anchors(body)
        # a page's <base> says where its relative links start, from where it landed
        base = urljoin(base, found["base"]) if found["base"] else base
        for href in found["hrefs"]:
            if href.lower().startswith(("javascript:", "mailto:", "tel:", "#")):
                continue
            # as a browser sends it: spaces and other letters escaped, an escape
            # already there kept, so analects can ask for what it was given
            full = quote(urljoin(base, href), safe=":/?#[]@!$&'()*+,;=%~")
            if full not in links:
                links.append(full)
    return {"text": to_text(body) if page_is_html else body.strip(), "links": links}


def _anchors(body: str) -> dict[str, Any]:
    """A page's `<base href>` and every `<a href>`, as an HTML parser reads them:
    quoted or not, entities decoded."""
    from html.parser import HTMLParser

    class Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.base: str | None = None
            self.hrefs: list[str] = []

        def handle_starttag(self, tag, attrs):
            href = dict(attrs).get("href")
            if not href:
                return
            if tag == "base" and self.base is None:
                self.base = href.strip()
            elif tag == "a":
                self.hrefs.append(href.strip())

    parser = Links()
    parser.feed(body)
    return {"base": parser.base, "hrefs": parser.hrefs}
