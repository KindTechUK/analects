"""What every planning page is read with, whichever portal or case service
publishes it (D57, D64): the rules that keep people out, the dates, the kinds of
application, the statuses and who decides.
"""

from __future__ import annotations

import html
import re
from datetime import datetime

#: What is captured of a page with nothing on it to read (read back as empty,
#: `polite.text_rows`).
NOTHING = "(nothing on this page to read)"

# ------------------------------------------------------------------ people

#: What an applicant that is an organisation is called. Anything else — a
#: private individual applying for a porch — is not read.
ORGANISATION = re.compile(r"\b(ltd|limited|llp|plc|lp|group|council|holdings|partners|"
                          r"partnership|trust|estate|estates|developments?|company|inc|"
                          r"corporation|authority)\b\.?$", re.I)
#: A person's title anywhere in the field: "Mr A Name Example Ltd" names a person
#: as well as a company, and is not read at all (found on a real portal, D57).
PERSON = re.compile(r"(^|\s)(mr|mrs|ms|miss|mx|dr|sir|lady|lord|rev|prof)\.?\s+[A-Z]", re.I)


def organisation_only(value: str) -> bool:
    return bool(ORGANISATION.search(value)) and not PERSON.search(value)


# ------------------------------------------------------------------ documents

#: The documents that say what is proposed, and who said what about it. Anything
#: else on the tab — drawings, forms, and above all anything a member of the
#: public sent in — is not listed. England and Wales name their consultees and
#: reports in their own words (D64).
DOCUMENTS = re.compile(
    r"planning statement|design and access statement|non-technical summary|"
    r"description of the (proposed )?development|technical review|"
    r"pre-application consultation report|screening (report|opinion|request)|"
    r"scoping (report|opinion|request)|committee report|report of handling|"
    r"officer'?s? report|delegated report|decision notice|environmental statement|"
    r"energy statement|sustainability statement|statement of community involvement|"
    r"consult(ation|ee) response.{0,4}("
    r"sepa|scottish environment|scottish water|naturescot|nature scot|"
    r"transport scotland|environmental health|historic environment|ssen|"
    r"national grid|health and safety|community council|environment agency|"
    r"natural england|historic england|natural resources wales|cadw|national highways|"
    r"lead local flood authority|local lead flood authority|llfa|thames water|"
    r"severn trent|anglian water|affinity water|northumbrian water|yorkshire water|"
    r"united utilities|welsh water|d[ŵw]r cymru)", re.I)
#: Correspondence is never listed, whatever else its title says: "EMAIL FROM
#: <a person> RE: REQUEST FOR RECONSIDERATION OF SCREENING OPINION" names
#: someone with no title to catch, and was listed once (Fife, D58).
CORRESPONDENCE = re.compile(r"\b(e-?mails?|letters?|correspondence|representations?|"
                            r"objections?|comments?|memos?|minutes?|notes? of)\b", re.I)
#: Consultees are public bodies; a statement is the developer's.
DEVELOPER_DOCS = re.compile(r"planning statement|design and access|non-technical summary|"
                            r"description of the (proposed )?development|"
                            r"pre-application consultation report|screening|scoping|"
                            r"environmental statement|energy statement|"
                            r"sustainability statement", re.I)


def worth_reading(description: str) -> bool:
    """A document that says what is proposed, and names nobody."""
    return bool(DOCUMENTS.search(description)) and not PERSON.search(description) \
        and not CORRESPONDENCE.search(description)


# ------------------------------------------------------------------ kinds

#: The reference's suffix says what kind of application it is. England's and
#: Wales's suffixes (OUT, REM, HYB…) are their own (D64); none is a Scottish one.
TYPE_BY_SUFFIX = [
    (r"/PAN$", "pan"), (r"/(EIA)?SCR(EEN)?$", "eia_screening"),
    (r"/(EIA)?SCO(P)?$", "eia_scoping"), (r"/PPP$", "ppp"),
    (r"/(FUL|FULL|EIA|MSC|AMC)$", "planning_permission"), (r"/LRB$", "local_review"),
    (r"/(OUT|OUTM|OUTEIA|OUTEI|OUTES|OUTPP|OA|OOM)$", "outline"),
    (r"/(REM|REMM|RM|RMA|RMM|ARM)$", "reserved_matters"),
    (r"/(HYB|HYBRID)$", "hybrid"),
    (r"/(FUL[A-Z]*|FFM|FA|MAF|MAJ)$", "planning_permission"),
    (r"/(ESO|EIASO|SO)$", "eia_scoping"), (r"/(ESS|EIASC|SC)$", "eia_screening"),
    # Ealing writes the kind straight after the number: "253874FUL" (D66b)
    (r"^\d+(FUL|FULL)$", "planning_permission"), (r"^\d+(OUT|OUTEIA)$", "outline"),
    (r"^\d+(REM|RES)$", "reserved_matters"), (r"^\d+(HYB|HYBRID)$", "hybrid"),
]
#: When the reference does not say, the portal's own name for the kind does,
#: and then the proposal's first words: "Hybrid planning application for…".
TYPE_BY_WORDS = [
    (r"\bhybrid\b", "hybrid"), (r"\breserved matters?\b", "reserved_matters"),
    (r"\boutline\b", "outline"), (r"\bscreening\b", "eia_screening"),
    (r"\bscoping\b", "eia_scoping"), (r"\bpermission in principle\b", "ppp"),
    (r"\bfull (planning )?(application|permission)\b", "planning_permission"),
]


#: A request for a screening or scoping opinion says so in its first words, and
#: that outranks the reference and the rest: Greenwich files one as "26/2370/EIA",
#: and Durham's asks for a screening opinion "in respect of a Reserved Matters
#: submission" (D66c).
OPINION_REQUEST = re.compile(r"\brequest for (an? )?((eia|environmental impact assessment) )?"
                             r"(screening|scoping) opinion", re.I)


def permit_type(reference: str, *words: str) -> str:
    for text in words:
        m = OPINION_REQUEST.search((text or "")[:120])
        if m:
            return "eia_" + m.group(4).casefold()
    for pattern, kind in TYPE_BY_SUFFIX:
        if re.search(pattern, reference.strip(), re.I):
            return kind
    for text in words:
        head = (text or "")[:80]
        for pattern, kind in TYPE_BY_WORDS:
            if re.search(pattern, head, re.I):
                return kind
    return "other"


# ------------------------------------------------------------------ statuses

#: Portal statuses, in the pack's words. A status not listed is not guessed.
STATUS = {
    "awaiting decision": "under_review", "pending consideration": "under_review",
    "under consideration": "under_review", "registered": "validated",
    "validated": "validated", "valid": "validated", "withdrawn": "withdrawn",
    "appeal lodged": "appealed", "appealed": "appealed", "appeal in progress": "appealed",
    "pan acknowledged": "notified", "pan received": "notified",
    "pending decision": "under_review", "current": "under_review",
    "in progress": "under_review", "registered application": "validated",
    "assessment stage": "under_review",
}
#: A neighbouring council's record of being consulted: its reference suffix
#: (Ealing's run on with no slash: 233930CONS), the first words of its
#: proposal, or a note anywhere in it. Its council is not the one that decides
#: (D66d).
NEIGHBOUR_SUFFIX = re.compile(r"(/(ADJ|ADJLPA|NAC)|\dCONS)$", re.I)
NEIGHBOUR_OPENING = re.compile(r"^\s*(proposal:\s*)?consultation (on|from)\b", re.I)
NEIGHBOUR_NOTE = re.compile(r"\bout of borough consultation\b"
                            r"|\badjacent (local planning )?authority consultation\b", re.I)


def is_neighbour_consultation(reference: str, proposal: str | None = None) -> bool:
    """Whether a record is a council being consulted on its neighbour's
    application, not the application itself (D66d)."""
    proposal = proposal or ""
    return bool(NEIGHBOUR_SUFFIX.search((reference or "").strip())
                or NEIGHBOUR_OPENING.search(proposal) or NEIGHBOUR_NOTE.search(proposal))


GRANTED = ("grant", "approv", "permit", "allowed", "consent")
REFUSED = ("refuse", "reject", "dismissed")
UNDECIDED = ("not available", "-", "", "application is not yet decided", "to be determined",
             "undecided", "pending")


def status_of(rows: dict[str, str], kind: str = "", *, status: str | None = None,
              decision: str | None = None) -> str | None:
    """The permit's status in the pack's words. A screening or scoping request
    is not granted or refused: it is answered (`determined`), and whether an
    EIA is required is its own value. A PAN is notified, whatever the page
    calls its acknowledgement. A decision that answers whether an EIA is needed
    ("EIA Not Required") is that answer, whatever the reference says the
    application is: it grants nothing (D66c). A withdrawn application is
    withdrawn, whatever else its page says about a decision (D66d)."""
    said = (decision if decision is not None else rows.get("Decision") or "").casefold()
    now = (status if status is not None else rows.get("Status") or "").casefold().strip()
    decided = said.strip() not in UNDECIDED
    if kind == "pan":
        return "notified"
    if STATUS.get(now) == "withdrawn" or re.search(r"\bwithdrawn\b", said):
        return "withdrawn"
    if kind in ("eia_screening", "eia_scoping"):
        return "determined" if decided else STATUS.get(now)
    if decided and eia_outcome(said):
        return "determined"
    if decided:
        if any(w in said for w in REFUSED):
            return "denied"
        if any(w in said for w in GRANTED):
            return "granted"
    return STATUS.get(now)


def eia_outcome(text: str) -> str | None:
    """`yes` or `no`, from a screening decision or a direction's outcome."""
    t = text.casefold()
    if re.search(r"\b(not required|no eia|environmental assessment not required|non-eia)\b", t):
        return "no"
    if re.search(r"\b(eia|environmental (impact )?assessment)\b.*\brequired\b", t):
        return "yes"
    return None


#: Who decides an application (D62), and the level each reads as. The first
#: that matches wins: "Local Review Body (Committee)" is a review body, not the
#: committee; "Secretary of State" decides a recovered appeal (D64).
LEVELS = (("full council", "full_council"), ("local review", "local_review_body"),
          ("secretary of state", "secretary_of_state"),
          ("welsh ministers", "welsh_ministers"), ("inspector", "inspector"),
          ("committee", "committee"), ("delegat", "delegated"))


def decision_level(value: str) -> str | None:
    low = value.casefold()
    return next((level for word, level in LEVELS if word in low), None)


# ------------------------------------------------------------------ text


def clean(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def table_rows(page: str) -> list[tuple[str, str]]:
    """Every `<th>label</th><td>value</td>` row on a page, in order."""
    return [(clean(k), clean(v)) for k, v in
            re.findall(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", page, re.S)]


def list_rows(page: str) -> list[tuple[str, str]]:
    """Every `<dt>label</dt><dd>value</dd>` pair on a page, in order. A label's
    own small print ("This can change during the process") is not its name."""
    out = []
    for k, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S):
        k = re.sub(r"(?s)<(div|small|span)[^>]*>.*?</\1>", " ", k)
        out.append((clean(k), clean(v)))
    return out


#: The formats a page writes a day in: `Thu 25 Jun 2026`, `25/06/2026`,
#: `17-03-25` (Ocella), `02 December 2025`, and the ISO an API sends.
DATE_FORMATS = ("%a %d %b %Y", "%d %b %Y", "%d/%m/%Y", "%d %B %Y", "%a %d %B %Y",
                "%d-%m-%y", "%d-%m-%Y", "%Y-%m-%d")


def iso_date(text: str) -> str | None:
    text = (text or "").strip()
    if re.match(r"\d{4}-\d{2}-\d{2}T", text):
        text = text[:10]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None
