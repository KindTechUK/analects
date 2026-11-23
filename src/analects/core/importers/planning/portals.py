"""A reader per council portal product (D57, D64).

An application is the same thing on every portal — a reference, a proposal, the
days it was received and validated, its status and decision, who decides it,
the deadlines that move, and the documents that say what is proposed — but each
product shows it in its own words. A portal says which pages to read, what to
keep of each, and which of its own labels means what. What is kept is always
the page's own labels (hard rule 6): a record quotes "Date Received: 08/05/2026"
where the page says so, never a label analects made up.

Every reader keeps a whitelist of rows. Agents, case officers, addresses of
applicants and neighbours are on the pages and are never among them (D57).
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit, urlunsplit

from .common import (PERSON, clean, decision_level, list_rows, organisation_only, table_rows,
                     worth_reading)


@dataclass(frozen=True)
class Page:
    """One page of an application: which tab it is, where, and what is kept."""
    tab: str
    url: str
    reduce: Callable[[Any], list[tuple[str, str]]]
    parse: str = "text"


@dataclass
class Portal:
    product: str
    #: a shared key → the portal's own labels for it, the first present wins
    fields: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: the portal's label → the permit property it is (a date)
    dates: dict[str, str] = field(default_factory=dict)
    counts: dict[str, str] = field(default_factory=dict)
    #: the rows that say who decides, in the order they are trusted
    levels: tuple[str, ...] = ()

    def claims(self, url: str) -> bool:
        raise NotImplementedError

    def pages(self, url: str) -> list[Page]:
        raise NotImplementedError

    def docket(self, url: str) -> str:
        """The page a person opens to see the application."""
        return url

    def reference(self, rows: dict[str, str], url: str) -> str | None:
        return first(rows, self.fields.get("reference", ()))[1]

    def label(self, rows: dict[str, str], key: str) -> tuple[str | None, str | None]:
        return first(rows, self.fields.get(key, ()))

    def value(self, rows: dict[str, str], key: str) -> str:
        return self.label(rows, key)[1] or ""

    def keep(self, label: str, value: str) -> bool:
        """Is this row one the reader reads? An applicant only when it is an
        organisation; a decision level only when it says one."""
        if label in self.fields.get("applicant", ()):
            return organisation_only(value)
        if label in self.levels:
            return bool(decision_level(value))
        wanted = {l for key, labels in self.fields.items() if key != "applicant"
                  for l in labels} | set(self.dates) | set(self.counts)
        return label in wanted and not PERSON.search(value)


def first(rows: dict[str, str], labels) -> tuple[str | None, str | None]:
    for label in labels:
        if rows.get(label) not in (None, ""):
            return label, rows[label]
    return None, None


# ------------------------------------------------------------------ Idox

#: Idox's dates tab, and the property each row is.
IDOX_DATES = {
    "Application Validated Date": "validated_at",
    "Last Date For Comments": "comments_until",
    # England's Idox: the last of the consultation periods to close (D64b)
    "Latest Consultation Expiry Date": "comments_until",
    "Neighbour Consultation Expiry Date": "neighbour_consultation_expires",
    "Latest Advertisement Expiry Date": "advert_expires",
    "Determination Deadline": "determination_deadline",
    "Actual Committee Date": "committee_at",
    "Committee Date": "committee_at",
    "Decision Made Date": "decided_at",
    "Decision Issued Date": "decided_at",
}
IDOX_COUNTS = {"Comments Received": "representations", "Objections": "objections",
               "Supporting": "supporting"}
DECISION_LEVEL_ROWS = ("Decision Level", "Expected Decision Level", "Decision Type")


def application_url(url: str, tab: str) -> str:
    parts = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    q["activeTab"] = tab
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), ""))


def publisher(page: str) -> str | None:
    """The council, as the page itself names it: the Idox skin's logo text
    ("The City of Edinburgh Council"), else its `og:title` after the last bar
    ("Planning & building standards | Falkirk Council"), else the footer's name.
    A council inferred from the address is never claimed (D57)."""
    m = re.search(r'id="logo".*?<span class="sr-only">([^<]*Council[^<]*)</span>', page, re.S)
    if m:
        return clean(m.group(1))
    m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page)
    if m and "|" in m.group(1):
        name = html.unescape(m.group(1).rsplit("|", 1)[1]).strip()
        if re.search(r"\bcouncil\b", name, re.I):
            return name
    m = re.search(r'id="footer.*?<strong>([^<]*Council[^<]*)</strong>', page, re.S)
    if m:
        return clean(m.group(1))
    # the WAM skin (Highland) names its council in its header and footer logo
    m = (re.search(r'id=["\']headertitle["\'].*?<a[^>]*>([^<]*Council[^<]*)</a>', page, re.S)
         or re.search(r'id=["\']footer-logo["\'].*?<span>([^<]*Council[^<]*)</span>', page, re.S))
    return clean(m.group(1)) if m else None


def heading(page: str) -> list[tuple[str, str]]:
    """An Idox page's heading, "25/00008/SCR | proposal | address": the one place
    a council that shows no summary table (East Lothian) still gives them."""
    m = re.search(r'(?s)<div class="addressCrumb">(.*?)</div>', page)
    return [("Heading", clean(m.group(1)))] if m else []


def counts(page: str) -> list[tuple[str, str]]:
    """The comments tab, reduced to its counts: nothing else on it is read."""
    text = clean(page)
    out = []
    for label in ("Total Consulted", "Comments Received", "Objections", "Supporting"):
        m = re.search(rf"\b{label}:\s*(\d[\d,]*)", text)
        if m:
            out.append((label, m.group(1).replace(",", "")))
    return out


def document_rows(page: str, base: str) -> list[tuple[str, str]]:
    """Idox's documents tab, reduced to the documents that say what is
    proposed: `(published date, "description | absolute link")`."""
    out = []
    # an empty cell is written `<td/>`; left alone, it swallows the next one
    page = re.sub(r"<td(\s[^>]*)?/>", "<td></td>", page)
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        links = re.findall(r'href="([^"]*/files/[^"]+)"', row)
        # select, date published, type, drawing number, description, view
        if len(cells) < 6 or not links:
            continue
        day, description = cells[1], cells[4]
        if not worth_reading(description):
            continue
        out.append((day, f"{description} | {urljoin(base, html.unescape(links[-1]))}"))
    return out


class Idox(Portal):
    """Idox Public Access: `…/applicationDetails.do?keyVal=…&activeTab=…`, one
    page per tab. Most councils in all three nations."""

    def __init__(self) -> None:
        super().__init__(
            product="idox",
            fields={"reference": ("Reference",), "proposal": ("Proposal",),
                    "received": ("Application Received",),
                    "validated": ("Application Validated",), "status": ("Status",),
                    "decision": ("Decision",),
                    "decided": ("Decision Issued Date", "Decision Date"),
                    "applicant": ("Applicant Name",), "type": ("Application Type",)},
            dates=IDOX_DATES, counts=IDOX_COUNTS, levels=DECISION_LEVEL_ROWS)

    def claims(self, url: str) -> bool:
        return "applicationDetails.do" in url

    def value(self, rows: dict[str, str], key: str) -> str:
        got = super().value(rows, key)
        if got or key not in ("reference", "proposal") or not rows.get("Heading"):
            return got
        parts = [p.strip() for p in rows["Heading"].split("|")]
        return parts[0] if key == "reference" else (parts[1] if len(parts) > 1 else "")

    def reference(self, rows: dict[str, str], url: str) -> str | None:
        return self.value(rows, "reference") or None

    def docket(self, url: str) -> str:
        return application_url(url, "summary")

    def pages(self, url: str) -> list[Page]:
        return [
            Page("summary", application_url(url, "summary"), lambda page: (
                [("Published by", publisher(page))] if publisher(page) else [])
                + (table_rows(page) or heading(page))),
            Page("dates", application_url(url, "dates"), table_rows),
            Page("comments", application_url(url, "neighbourComments"), counts),
            Page("details", application_url(url, "details"), lambda page: [
                (k, v) for k, v in table_rows(page)
                if (k == "Applicant Name" and organisation_only(v))
                or (k in DECISION_LEVEL_ROWS and decision_level(v))
                or k == "Application Type"]),
        ]

    def documents(self, url: str) -> Page:
        docs = application_url(url, "documents")
        return Page("documents", docs, lambda page, b=docs: document_rows(page, b))


# ------------------------------------------------------------------ Atrium

class Atrium(Portal):
    """Atrium planning registers (`…/Planning/Display/R/2026/0337/FFM`, or
    `…/Planning/Display?applicationNumber=…`): one page with every tab on it.
    Four skins were found — `div` rows, two kinds of `dl`, and a table of
    `label` cells that names the application only in its title (Vale of
    Glamorgan) — each with its own labels, so every label a council was seen to
    use is listed (D64b, D66b).

    Some councils put a disclaimer in front of the register; `fetch` agrees to
    it, once per council, and says so (D64)."""

    def __init__(self) -> None:
        super().__init__(
            product="atrium",
            fields={"reference": ("Heading",), "proposal": ("Proposal",),
                    "received": ("Date Received", "Received", "Application Received Date"),
                    "validated": ("Date Valid", "Validated", "Valid Date",
                                  "Application Validated Date"),
                    "status": ("Status",), "decision": ("Decision",),
                    "decided": ("Decision Date", "Decision Issued Date"),
                    "applicant": ("Applicant", "Applicants Name", "Applicant Name"),
                    "type": ("Application Type",), "easting": ("Easting",),
                    "northing": ("Northing",)},
            dates={"Consultation Expiry": "comments_until",
                   "Consult Expiry Date": "comments_until",
                   "Expiry": "determination_deadline",
                   "Target Date": "determination_deadline",
                   "Decision Date": "decided_at",
                   "Committee Date": "committee_at"},
            levels=("Decision Level", "Committee Delegated", "Decision Type"))

    def claims(self, url: str) -> bool:
        return "/Planning/Display" in url

    def reference(self, rows: dict[str, str], url: str) -> str | None:
        ref = atrium_reference(url)
        heading = rows.get("Heading") or ""
        return ref if ref and ref in heading else None

    def pages(self, url: str) -> list[Page]:
        return [Page("all", url, lambda page, u=url: atrium_rows(page, u, self))]


def atrium_reference(url: str) -> str | None:
    parts = urlsplit(url)
    return (parse_qs(parts.query).get("applicationNumber") or [None])[0] \
        or unquote(parts.path.split("/Planning/Display/", 1)[-1]).strip("/") or None


def atrium_rows(page: str, url: str, portal: Portal) -> list[tuple[str, str]]:
    main = re.search(r'(?s)<main\b.*?</main>', page)
    body = main.group(0) if main else page
    rows: list[tuple[str, str]] = []
    who = atrium_publisher(page[:main.start()] if main else page)
    if who:
        rows.append(("Published by", who))
    # the heading that names the application: "Planning Application Details
    # for : P/25/247/HYB", not the register's own "Planning Register"
    ref = atrium_reference(url) or ""
    headings = [clean(h) for h in re.findall(r"(?s)<h1[^>]*>(.*?)</h1>", page)]
    named = next((h for h in headings if ref and ref in h), None)
    title = re.search(r"(?s)<title[^>]*>(.*?)</title>", page)
    if not named and title and ref and ref in clean(title.group(1)):
        named = clean(title.group(1))            # the fourth skin names it only here
    if named:
        rows.append(("Heading", named))
    pairs = [(clean(k), clean(v)) for k, v in re.findall(
        r'<div class="col-4[^"]*">(.*?)</div>\s*<div class="col-8[^"]*">(.*?)</div>', body, re.S)]
    pairs += list_rows(body)
    pairs += [(clean(k), clean(v)) for k, v in re.findall(
        r'<td>\s*<label[^>]*>(.*?)</label>\s*</td>\s*<td>(.*?)</td>', body, re.S)]
    if not any(k == "Proposal" for k, _ in pairs):
        # the third skin writes the proposal only as its heading's third line
        h3 = re.search(r"(?s)<h3[^>]*>(.*?)</h3>", body)
        if h3:
            pairs.append(("Proposal", clean(h3.group(1))))
    seen = set()
    for k, v in pairs:
        if k in seen or not v or v == "-":
            continue
        if portal.keep(k, v):
            seen.add(k)
            rows.append((k, v))
    rows += [(day, value) for day, value in atrium_documents(body, url)]
    return rows


def atrium_publisher(head: str) -> str | None:
    """The council as the register names itself: in its title, or in the
    masthead above the application — never from what the application lists
    ("Response to Oxfordshire County Council" is a document, D64b)."""
    # the title's last part: "Planning register | Planning register | West
    # Northamptonshire Council" names the council last (D66b)
    for pattern in (r"<title>[^<]*\|\s*([^<|]*Council[^<|]*)</title>",
                    r">\s*([A-Z][A-Za-z&' ]+ (?:County Borough|Borough|District|City|County) "
                    r"Council)\s*<"):
        m = re.search(pattern, head)
        if m:
            return clean(m.group(1))
    return None


def atrium_documents(page: str, url: str) -> list[tuple[str, str]]:
    """The documents listed that say what is proposed: `(date, "description |
    link")`, as on an Idox documents tab."""
    out = []
    for attrs, row in re.findall(r"(?s)<tr([^>]*)>(.*?)</tr>", page):
        day = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", clean(row))
        link = re.search(r'<a[^>]+href="([^"]*/Document/Download\?[^"]+)"[^>]*>(.*?)</a>', row,
                         re.S)
        if link and day:
            description, where = clean(link.group(2)), urljoin(url, html.unescape(link.group(1)))
        elif day and "data-recordNumber" in attrs:
            # the third skin opens a document in the browser, with no link: the
            # lead points at the register, marked with the document's number
            image = re.search(r'data-imageID="([\d.]+)"', attrs)
            cells = re.findall(r"(?s)<td[^>]*>(.*?)</td>", row)
            description = clean(cells[0]) if cells else ""
            where = f"{url}#document-{image.group(1).split('.')[0] if image else len(out)}"
        else:
            continue
        if worth_reading(description):
            out.append((day.group(1), f"{description} | {where}"))
    return out


# ------------------------------------------------------------------ Agile

AGILE_API = "https://planningapi.agileapplications.co.uk/api/application/{id}#client={client}"
#: What is read of Agile's record: its own keys. Its applicant, agent and
#: officer fields — names, emails, telephone numbers — are not among them.
AGILE_KEYS = ("reference", "proposal", "applicationType", "statusDescription", "decisionText",
              "receivedDate", "validDate", "decisionDate", "decisionDueDate",
              "publicityEndDate", "committeeDate", "levelOfDecisionDescription",
              "applicantName", "easting", "northing", "appealLodgedDate", "appealDecision")


class Agile(Portal):
    """Agile Applications (`planning.agileapplications.co.uk/<council>/
    application-details/<id>`): a page drawn in the browser from one JSON
    record, read from its API with the council named in a header (D64)."""

    def __init__(self) -> None:
        super().__init__(
            product="agile",
            fields={"reference": ("reference",), "proposal": ("proposal",),
                    "received": ("receivedDate",), "validated": ("validDate",),
                    "status": ("statusDescription",), "decision": ("decisionText",),
                    "decided": ("decisionDate",), "applicant": ("applicantName",),
                    "type": ("applicationType",), "easting": ("easting",),
                    "northing": ("northing",)},
            dates={"decisionDueDate": "determination_deadline",
                   "publicityEndDate": "comments_until", "committeeDate": "committee_at",
                   "decisionDate": "decided_at"},
            levels=("levelOfDecisionDescription",))

    PATH = re.compile(r"agileapplications\.co\.uk/([^/]+)/application-details/(\d+)")

    def claims(self, url: str) -> bool:
        return bool(self.PATH.search(url))

    def pages(self, url: str) -> list[Page]:
        client, number = self.PATH.search(url).groups()
        return [Page("all", AGILE_API.format(id=number, client=client.upper()),
                     lambda record: agile_rows(record, self), parse="json")]


def agile_rows(record: Any, portal: Portal) -> list[tuple[str, str]]:
    if not isinstance(record, dict):
        return []
    out = []
    for key in AGILE_KEYS:
        value = record.get(key)
        if value in (None, "", 0):
            continue
        value = " ".join(str(value).split())
        if portal.keep(key, value) or key in ("easting", "northing"):
            out.append((key, value))
    return out


# ------------------------------------------------------------------ Ocella

class Ocella(Portal):
    """Ocella (`…/OcellaWeb/planningDetails?reference=…`): one page, a table of
    bold labels. The neighbours row carries the day comments are due."""

    def __init__(self) -> None:
        super().__init__(
            product="ocella",
            fields={"reference": ("Reference",), "proposal": ("Proposal",),
                    "received": ("Received",), "validated": ("Validated",),
                    "status": ("Status",), "decision": ("Status",),
                    "decided": ("Decided",)},
            dates={"Decision By": "determination_deadline", "Decided": "decided_at",
                   "Neighbours": "comments_until"})

    def claims(self, url: str) -> bool:
        return "/OcellaWeb/planningDetails" in url

    def pages(self, url: str) -> list[Page]:
        return [Page("all", url, lambda page: ocella_rows(page, self))]


def ocella_rows(page: str, portal: Portal) -> list[tuple[str, str]]:
    out = []
    who = re.search(r"(London Borough of [A-Z][a-z]+|[A-Z][A-Za-z ]+ (?:Borough|District|"
                    r"City) Council)", page)
    if who:
        out.append(("Published by", who.group(1)))
    for k, v in re.findall(r"<td[^>]*>\s*<strong>(.*?)</strong>\s*</td>\s*<td[^>]*>(.*?)</td>",
                           page, re.S):
        k, v = clean(k), clean(v)
        if v and portal.keep(k, v):
            out.append((k, v))
    return out


def ocella_date(label: str, value: str) -> str:
    """Ocella's neighbours row is two dates in one: the day comments are due is
    the second ("Consultation Started : 31-03-25, Comments Due : 02-05-25")."""
    if label == "Neighbours":
        m = re.search(r"Comments Due\s*:\s*(\S+)", value)
        return m.group(1) if m else ""
    return value


# ------------------------------------------------------------------ the rest

# ------------------------------------------------------------------ North Lincolnshire

class NorthLincs(Portal):
    """North Lincolnshire's own portal (`apps.northlincs.gov.uk/application/<ref>`):
    one page, a table of labelled rows, with the application's grid reference. Its
    comments list names the people who wrote in, and is never read (D66)."""

    def __init__(self) -> None:
        super().__init__(
            product="northlincs",
            fields={"reference": ("Reference",), "proposal": ("Proposed development",),
                    "validated": ("Date valid",), "decision": ("Decision",),
                    "decided": ("Decision date",), "type": ("Application type",),
                    "grid": ("Grid reference",)},
            dates={"Consultation end date": "comments_until", "Decision date": "decided_at"})

    def claims(self, url: str) -> bool:
        return "apps.northlincs.gov.uk/application/" in url

    def pages(self, url: str) -> list[Page]:
        return [Page("all", url, lambda page: northlincs_rows(page, self))]

    def value(self, rows: dict[str, str], key: str) -> str:
        if key in ("easting", "northing"):
            m = re.match(r"\s*(\d{5,6})\s*,\s*(\d{5,7})\b", rows.get("Grid reference") or "")
            return (m.group(1) if key == "easting" else m.group(2)) if m else ""
        return super().value(rows, key)


def northlincs_rows(page: str, portal: Portal) -> list[tuple[str, str]]:
    # the application's own table, which ends where its documents begin
    body = page.split("<h2>Documents</h2>", 1)[0].split("<h2>Comments</h2>", 1)[0]
    out = []
    for k, v in re.findall(r"<td[^>]*data-flux-cell>\s*([^<]+?)\s*</td>\s*"
                           r"<td[^>]*data-flux-cell>(.*?)</td>", body, re.S):
        k, v = clean(k), clean(v)
        if v and v != "-" and portal.keep(k, v):
            out.append((k, v))
    return out


PORTALS: list[Portal] = [Idox(), Atrium(), Agile(), Ocella(), NorthLincs()]
BY_PRODUCT = {p.product: p for p in PORTALS}

#: Products with no reader yet, by what their pages' addresses look like, and
#: why (D64b). An application on one is a lead, read by hand.
UNREAD = [
    (re.compile(r"/pr/s/"), "Arcus (a Salesforce site drawn in the browser)"),
    (re.compile(r"NECSWS|PlanningExplorer|/Northgate/", re.I),
     "NEC (Northgate), which refuses any reader that is not a named browser"),
    (re.compile(r"acolnet", re.I), "Acolnet"),
    (re.compile(r"tascomi", re.I), "Tascomi"),
]


def portal_for(url: str) -> Portal | None:
    return next((p for p in PORTALS if p.claims(url)), None)


def unread_product(url: str) -> str:
    return next((why for pattern, why in UNREAD if pattern.search(url)),
                f"a portal analects has no reader for ({urlsplit(url).netloc})")


def json_body(body: Any) -> Any:
    return json.loads(body) if isinstance(body, str) else body
