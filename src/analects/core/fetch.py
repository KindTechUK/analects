"""Reading a page the graph has only ever been told about.

The oldest gap in this project, open since slice 5: Epoch names a primary
document for every site it lists — an air permit, an SEC filing, a utility
board update, a builder's own project page — and the importer stored the
aggregator row and dropped the link. So every imported value sits at the
aggregator's weight of 0.40, one source deep, flagged for verification forever,
next to a URL nobody followed.

`--fetch` follows it. What comes back is the text an event is checked against,
exactly as `--text-file` would be, so hard rule 6 applies unchanged: the quote
must be in what the page actually said.

Three things this deliberately does not do.

**It is off unless the config says otherwise.** The engine making outbound
requests is the user's decision, not an importer's, and `fetch: off` is the
default (D39). The refusal names the setting rather than failing obscurely.

**It does not read the article for you.** HTML to text is tags stripped and
whitespace folded; a page's navigation, cookie banner and footer come with it.
The Mortenson page that motivated this slice has eighteen hundred characters of
menu before a word of content. That is fine, and it is why the quote still has
to come from a person or an agent who read the page: what the fetcher provides
is something to check a quote *against*, never something to extract claims from
unread (D39b).

**It does not follow links.** One URL, one document. A page that cites five
others is five more decisions, each of which someone makes.

**A PDF is read for its text layer** (D58). A planning statement is where a
developer says how many megawatts, how much diesel and how many jobs, and it is
only ever a PDF. `pypdf` reads the text a PDF carries; a scanned one carries
none, and is refused with that reason rather than stored empty. A council's
portal hands out its documents only within the session its documents tab
opened, as a browser does, so one run keeps its cookies (never across runs).
"""

from __future__ import annotations

import html
import re
from typing import Callable

from .config import Config, load_config

#: Elements whose text is never the document: scripts, styling, and the
#: furniture every page carries around its content.
STRIPPED = ("script", "style", "svg", "noscript", "nav", "header", "footer",
            "template", "iframe")

DEFAULT_TIMEOUT = 20
#: A planning statement with its figures runs to a few megabytes of PDF.
DEFAULT_MAX_BYTES = 20_000_000
#: Identifying the tool is the polite minimum; a site that refuses it refuses it.
USER_AGENT = "analects/0.2 (open research record; +https://github.com/KindTechUK/analects)"

#: Hosts that answer only with a key, and the environment variable that holds
#: it. The key is sent as HTTP Basic auth to that host alone; it is never put in
#: a URL, analects.yaml, the reads log or a capture (D61).
CREDENTIALS = {"api.company-information.service.gov.uk": "COMPANIES_HOUSE_API_KEY"}


def credential_for(url: str) -> tuple[str, str | None] | None:
    """The variable a URL's host needs, and its value if set: from the
    environment, else from the `.env` beside analects.yaml (never the repository's).
    None for a host that needs no key."""
    import os
    from urllib.parse import urlsplit
    var = CREDENTIALS.get(urlsplit(url).netloc)
    if not var:
        return None
    return var, os.environ.get(var) or secrets().get(var) or None


def secrets() -> dict[str, str]:
    """`KEY=value` lines from `.env` beside analects.yaml: where a person keeps a key
    so every shell has it, outside any repository (D61)."""
    from .config import config_path
    f = config_path().parent / ".env"
    if not f.is_file():
        return {}
    out = {}
    for line in f.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    return out


class FetchError(Exception):
    """The page could not be read. The message says what to do instead."""


def _setting(cfg: Config, key: str, default):
    block = cfg.data.get("fetch")
    if isinstance(block, dict):
        return block.get(key, default)
    return default


ON = {"on", "allowed", "true"}
#: Recording a research run fetches the pages its report cites, and nothing else
#: does (D55): the researcher never saw analects, so the recorder reads what it cited.
RECORD = "record"


def fetch_mode(cfg: Config) -> str:
    """`off` (the default), `on`, or `record`."""
    block = cfg.data.get("fetch", "off")
    mode = str(block.get("mode", "off") if isinstance(block, dict) else block).casefold()
    return "on" if mode in ON else (RECORD if mode == RECORD else "off")


def fetch_allowed(cfg: Config, purpose: str | None = None) -> bool:
    """`fetch: off` (the default), `fetch: on`, `fetch: record` (only while a
    research run is recorded, D55), or any of them as `fetch: {mode: ...}`."""
    mode = fetch_mode(cfg)
    return mode == "on" or (mode == RECORD and purpose == RECORD)


#: What a researcher is told when analects may read pages itself (D64c).
READ_RULE = ("Read each page through analects: `analects read <url> --out <file>` and give that file "
             "as `text_file`, or, with no shell, read(op=\"page\", url=…) and quote from "
             "its `text`. For a document a portal lists, name the page listing it too "
             "(`--via`, or via=…). If analects cannot read it, say `unreachable`: do not fetch "
             "it another way.")


def reading_rules(cfg: Config) -> tuple[list[str], str]:
    """The extra rule and the 'do not' wording a research brief carries: with
    `fetch: record` or `on`, researchers read through `analects read` (D64c)."""
    if fetch_allowed(cfg, RECORD):
        return [READ_RULE], "run any analects command but `analects read`"
    return [], "run any analects command"


def to_text(body: str) -> str:
    """HTML to the words a reader would see. Plain text passes through."""
    if "<" not in body:
        return body.strip()
    out = re.sub(r"(?is)<(%s)[^>]*>.*?</\1>" % "|".join(STRIPPED), " ", body)
    out = re.sub(r"(?is)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", out)
    out = re.sub(r"(?s)<[^>]+>", " ", out)
    out = html.unescape(out)
    out = re.sub(r"[ \t\xa0]+", " ", out)
    out = re.sub(r" *\n *", "\n", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


_OPENER = None


def _new_opener():
    """A browser of its own: an empty cookie jar."""
    import http.cookiejar
    import urllib.request
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        urllib.request.HTTPSHandler(context=_tls()))


def _opener():
    """One cookie jar for the life of this process: a portal's document links
    work only in the session that listed them (D58)."""
    global _OPENER
    if _OPENER is None:
        _OPENER = _new_opener()
    return _OPENER


class Session:
    """One reading's own browser (D64c): its cookies, shared only between a
    listing and its document, and what each page asked for turned out to be —
    where it landed, and whether it was a PDF. Nothing outlives the reading."""

    def __init__(self):
        self.opener = _new_opener()
        self.landed: dict[str, str] = {}
        self.pdf: set[str] = set()
        self.kind: dict[str, str] = {}         # the media type each page came back as


#: Agile's planning API answers only when the council is named in headers; analects
#: writes the council on the address it reads, as `#client=SLOUGH`, so each
#: council's record is its own reading (D64). A fragment is never sent.
AGILE_API = "planningapi.agileapplications.co.uk"


def _asked_as(url: str) -> tuple[str, dict[str, str]]:
    """The address to ask, and the headers the host needs beyond ours."""
    from urllib.parse import parse_qs, urlsplit
    parts = urlsplit(url)
    bare = url.split("#", 1)[0]
    if parts.netloc == AGILE_API:
        client = (parse_qs(parts.fragment).get("client") or [""])[0]
        return bare, {"x-client": client, "x-product": "CITIZENPORTAL", "x-service": "PA",
                      "Accept": "application/json"}
    return bare, {}


#: The hosts whose register disclaimer was agreed to in this process (D64): a
#: person agreed to agree to it, and the reader says so in its report.
AGREED: list[str] = []


def _agree(page_url: str, body: str, timeout: int, opener=None):
    """A council register that shows a disclaimer before an application
    (`/Disclaimer?returnUrl=…`, an "Agree" form): submit its form, as a person
    presses Agree, so the application can be read. Only a form that posts to
    the register's own `/Disclaimer/Accept…` is ever submitted."""
    import urllib.request
    from urllib.parse import urlencode, urljoin, urlsplit
    if "/disclaimer" not in urlsplit(page_url).path.casefold():
        return False
    for attrs, inner in re.findall(r"(?is)<form([^>]*)>(.*?)</form>", body):
        action = re.search(r'action="([^"]+)"', attrs)
        if not action or "/disclaimer/accept" not in action.group(1).casefold() \
                or not re.search(r'method="post"', attrs, re.I):
            continue
        fields = {n: html.unescape(v) for n, v in re.findall(
            r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', inner)}
        fields.update({n: html.unescape(v) for n, v in re.findall(
            r'<input[^>]*name="([^"]+)"[^>]*type="hidden"[^>]*value="([^"]*)"', inner)})
        target = urljoin(page_url, html.unescape(action.group(1)))
        if urlsplit(target).netloc != urlsplit(page_url).netloc:
            return False
        request = urllib.request.Request(target, data=urlencode(fields).encode(),
                                         headers={"User-Agent": USER_AGENT})
        with (opener or _opener()).open(request, timeout=timeout) as response:
            response.read(1)
        AGREED.append(urlsplit(page_url).netloc)
        return True
    return False


def retry_after(value: str | None) -> int | None:
    """The seconds a server asks to be left before it is asked again, from its
    `Retry-After` header: a count of seconds, or an HTTP date (RFC 9110)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return int(value)
    from datetime import datetime, timezone
    from email.utils import parsedate_to_datetime
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, int((when - datetime.now(timezone.utc)).total_seconds()))


def disclaimers(cfg: Config) -> str:
    """`agree` (the default, D64b) or `refuse`: whether analects presses a register's
    Agree for you, under `fetch: {disclaimers: …}` (D64c)."""
    return "refuse" if str(_setting(cfg, "disclaimers", "agree")).casefold() == "refuse" \
        else "agree"


def _read(url: str, timeout: int, max_bytes: int, *, agree: bool = True,
          session: "Session | None" = None) -> str | bytes:
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit

    asked = url
    url, extra = _asked_as(url)
    headers = {"User-Agent": USER_AGENT, **extra}
    needed = credential_for(url)
    if needed:
        var, key = needed
        if not key:
            raise FetchError(f"{url.split('?')[0]} needs a key: set {var} in the "
                             "environment (never in analects.yaml)")
    request = urllib.request.Request(url, headers=headers)
    if needed:
        import base64
        # unredirected: urllib carries ordinary headers to wherever a 30x
        # points, and the key goes to this host alone (D61)
        request.add_unredirected_header(
            "Authorization", "Basic " + base64.b64encode(f"{key}:".encode()).decode())
    try:
        for attempt in (1, 2):
            with (session.opener if session else _opener()).open(
                    request, timeout=timeout) as response:
                raw = response.read(max_bytes + 1)
                charset = response.headers.get_content_charset() or "utf-8"
                kind = response.headers.get_content_type()
                landed = response.geturl()
            if attempt == 1 and kind == "text/html" and landed != url \
                    and "/disclaimer" in urlsplit(landed).path.casefold():
                if not agree:
                    # told not to agree for the person: say so, and stop (D64c)
                    raise FetchError(
                        f"{urlsplit(landed).netloc} asks you to agree to its disclaimer "
                        "first, and analects.yaml says not to (`fetch: {disclaimers: refuse}`). "
                        "Open it yourself, or leave it.")
                if _agree(landed, raw.decode(charset, "replace"), timeout,
                          session.opener if session else None):
                    continue      # agreed: ask for the application again
            break
        if session is not None:
            session.landed[asked] = landed
            session.kind[asked] = kind
    except FetchError:
        raise
    except urllib.error.HTTPError as exc:
        # a server that says when to come back is taken at its word (D66)
        wait = retry_after(exc.headers.get("Retry-After") if exc.headers else None)
        raise FetchError(
            f"{url} returned {exc.code}"
            + (f" and asks to be asked again in {wait} s" if wait is not None else "")
            + ". Many sources refuse automated requests; open it yourself and pass the "
            "text with --text-file.") from exc
    except Exception as exc:                        # URLError, timeout, DNS, TLS
        raise FetchError(f"could not fetch {url}: {exc}") from exc
    if len(raw) > max_bytes:
        raise FetchError(
            f"{url} is larger than {max_bytes:,} bytes. Save the part you are "
            f"quoting and pass it with --text-file.")
    if kind == "application/pdf" or raw[:5] == b"%PDF-":
        return raw
    return raw.decode(charset, "replace")


#: Fewer letters than this over a whole PDF is no text layer: a scan carries none,
#: or a stray page number. A one-page notice still carries far more.
PDF_MIN_CHARS = 20


def pdf_text(data: bytes, url: str = "this PDF") -> str:
    """The text a PDF carries, page by page. A scanned PDF carries none."""
    import io
    import logging

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
    except (PdfReadError, ValueError, KeyError) as exc:
        raise FetchError(f"{url} is not a PDF that can be read ({exc})") from exc
    text = "\n\n".join(p for p in pages if p)
    if len(re.sub(r"\s", "", text)) < PDF_MIN_CHARS:
        raise FetchError(
            f"{url} has no text in it ({len(pages)} page(s) of PDF): it is "
            f"probably scanned. Read it yourself and pass the passage you quote "
            f"with --text-file.")
    return text


#: The reader every fetch uses unless one is passed: the golden sessions and
#: tests set it to replay captured pages, so none of them touches the network.
READER: Callable[[str, int, int], str | bytes] | None = None


def _tls():
    """Verify certificates the way the operating system does. Several councils'
    portals send no intermediate certificate, and some chain to roots newer than
    Python's bundle; a browser or curl fetches the one and trusts the other.
    Verification is never turned off: a certificate the OS rejects is still
    refused (D57)."""
    import ssl
    try:
        import truststore
    except ImportError:                             # pragma: no cover
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def fetch(url: str, cfg: Config | None = None,
          reader: Callable[[str, int, int], str | bytes] | None = None,
          purpose: str | None = None, raw: bool = False,
          session: Session | None = None) -> str:
    """The text of a page, for a quote to be checked against.

    `reader` is the seam the tests and the golden sessions use: a session that
    replayed a live request would not be a golden session (D26).
    """
    cfg = cfg or load_config()
    if not fetch_allowed(cfg, purpose):
        raise FetchError(
            "fetching is off. This graph does not make outbound requests unless "
            "you allow it: set `fetch: on` in analects.yaml (or `fetch: record` to fetch "
            "only while recording a research run), or read the page yourself "
            "and pass it with --text-file.")
    if not str(url).lower().startswith(("http://", "https://")):
        raise FetchError(f"{url!r} is not a URL that can be fetched")
    from .polite import host_limit
    timeout = int(_setting(cfg, "timeout", DEFAULT_TIMEOUT))
    max_bytes = int(_setting(cfg, "max_bytes", DEFAULT_MAX_BYTES))
    # a host that publishes whole datasets says how large, and how slow, they
    # are; a limit in analects.yaml that is larger still wins (D62)
    timeout = max(timeout, int(host_limit(url, "timeout", 0)))
    max_bytes = max(max_bytes, int(host_limit(url, "max_bytes", 0)))
    if reader or READER:
        body = (reader or READER)(url, timeout, max_bytes)
    else:
        body = _read(url, timeout, max_bytes, agree=disclaimers(cfg) == "agree",
                     session=session)
    if isinstance(body, bytes):
        if body[:5] != b"%PDF-":
            body = body.decode("utf-8", "replace")
        else:
            if session is not None:
                session.pdf.add(url)
            return pdf_text(body, url)
    text = to_text(body)
    if raw and text.strip():
        # an importer that reads a page's tables needs its markup; what it
        # captures is still only what it read (D57)
        return body
    if not text.strip():
        raise FetchError(
            f"{url} came back empty once the markup was removed. It may be "
            f"rendered by JavaScript; open it yourself and use --text-file.")
    return text
