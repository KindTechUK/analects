"""The national casework services: who decides above a council (D57, D64).

- **DPEA** (Scotland): appeals, Ministers' recalls and EIA directions;
- **the Planning Inspectorate** (England): appeals decided by an inspector,
  appeals the Secretary of State recovers and applications called in — on the
  Appeals Casework Portal for a case started before 2026, and on the new
  "comment on a planning appeal" service after;
- **the national infrastructure register** (England and Wales): development
  consent for nationally significant projects, which a data centre may opt into
  by a section 35 direction (since January 2026);
- **PEDW** (Wales): appeals, call-ins, and Developments of National Significance
  (and their successor, Significant Infrastructure Projects).

Each is a case page with a whitelist of labels. Inspectors, reporters, case
officers, agents, and appellants — who can be private people — are never read;
an appellant is read only as an organisation.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from .common import clean, list_rows, organisation_only


@dataclass(frozen=True)
class Case:
    service: str                 # dpea | pins | nsip | pedw
    url: str                     # the page read
    reduce: Callable[[Any], list[tuple[str, str]]]
    parse: str = "text"
    publisher: str = ""
    #: a second page the case is read from (the register's CSV row for NSIP)
    keep_sig: str | None = None


# ------------------------------------------------------------------ DPEA

#: DPEA's labels, and the ones this reads. Named people — agents, case owners,
#: reporters, and the main contact, who can be a private appellant — are never
#: among them.
DPEA_LABELS = ("Case Reference (type of case)", "Site address", "Case Detail",
               "Type of application submitted to authority", "Date of receipt to DPEA",
               "Date of receipt to PAD", "Date decision issued (Decision of Case)",
               "Date decision issued",
               "Authority (and reference)", "Date of application",
               "Date of authority’s decision", "Reason for appeal",
               "How the case is to be decided", "Jurisdiction Status", "Case Status",
               "DPEA target date")
DPEA_TYPES = {"planning permission appeal": "appeal", "recalled appeal": "ministerial_recall",
              "screening direction": "eia_direction",
              "called-in": "ministerial_recall", "call-in": "ministerial_recall",
              "eia direction": "eia_direction", "environmental impact assessment": "eia_direction"}


def dpea_fields(page: str) -> list[tuple[str, str]]:
    """DPEA's case page: each known label, and the text that follows it."""
    from ...fetch import to_text
    body = re.sub(r"(?is)<head.*?</head>", " ", page)
    lines = [l.strip() for l in to_text(body).splitlines() if l.strip()]
    out = []
    # the page names its publisher in its title: "Scottish Government - DPEA - …"
    m = re.search(r"<title>\s*(Scottish Government\s*-\s*DPEA)", page)
    if m:
        out.append(("Published by", clean(m.group(1))))
    for i, line in enumerate(lines[:-1]):
        if line in DPEA_LABELS and line not in dict(out):
            out.append((line, lines[i + 1]))
        elif line == "Case overview" and line not in dict(out):
            # DPEA's own latest update: its dated heading and the line after it
            out.append((line, " ".join(lines[i + 1:i + 3])))
    return out


# ------------------------------------------------------------------ PINS

#: The Appeals Casework Portal's labels this reads. The appellant, agent, case
#: officer and site address rows are on the page, and are not.
ACP_LABELS = ("Case Type", "Start Date", "Local Planning Authority", "Procedure", "Status",
              "Interested Party Comments due", "Decision and Outcome", "Event Date",
              "Decision Date", "Jurisdiction", "LPA Reference")


def acp_fields(page: str) -> list[tuple[str, str]]:
    out = [("Published by", "Planning Inspectorate")] \
        if "Planning Inspectorate" in page else []
    ref = re.search(r"Reference:\s*(APP/[A-Z0-9/]+)", clean(page))
    if ref:
        out.append(("Reference", ref.group(1)))
    for label, value in re.findall(
            r'<td class="ViewCaseLabelTitle"[^>]*>\s*<span[^>]*>(.*?)</span>\s*</td>\s*'
            r'<td[^>]*>(.*?)</td>', page, re.S):
        label, value = clean(label), clean(value)
        if label in ACP_LABELS and value and label not in dict(out):
            out.append((label, value))
    return out


#: The new service's summary rows this reads. Its "Applicant" and "Appeal site"
#: rows name the person who appealed and where they live, and are not read.
APPEAL_LABELS = ("Appeal reference", "Appeal type", "Appeal procedure",
                 "Local planning authority", "Application number")


def appeal_fields(page: str) -> list[tuple[str, str]]:
    main = re.search(r"(?s)<main\b.*?</main>", page)
    body = main.group(0) if main else page
    out = [("Published by", "Planning Inspectorate")]
    h1 = re.search(r"(?s)<h1[^>]*>(.*?)</h1>", body)
    if h1:
        out.append(("Heading", clean(h1.group(1))))
    out += [(k, v) for k, v in list_rows(body) if k in APPEAL_LABELS and v]
    text = clean(body)
    for pattern in (r"You can comment on this appeal until [^.]*?\d{4}\.",
                    r"The deadline for comment was [^.]*?\d{4}\.",
                    r"(?:The )?(?:inquiry|hearing) will (?:start|be held) [^.]*?\d{4}\.",
                    r"(?:Allowed|Dismissed|Split decision|Allowed in part)\b[^.]{0,40}?"
                    r"\d{1,2} \w+ \d{4}"):
        m = re.search(pattern, text, re.I)
        if m:
            out.append(("Said", m.group(0)))
    return out


# ------------------------------------------------------------------ NSIP

NSIP_REGISTER = ("https://national-infrastructure-consenting.planninginspectorate.gov.uk/"
                 "api/applications-download")
#: The register's columns this reads (the whole register is one CSV, Open
#: Government Licence). The applicant is read only as an organisation.
NSIP_COLUMNS = ("Project reference", "Project name", "Applicant name", "Application type",
                "Region", "Grid reference - Easting", "Grid reference - Northing:", "Stage",
                "Description", "Anticipated submission period", "Date of application",
                "Date application accepted", "Date Examination started",
                "Examining Authority's anticipated close of examination",
                "Date Examination closed", "Date of recommendation", "Date of decision",
                "Date withdrawn")


def nsip_rows(body: str, reference: str) -> list[tuple[str, str]]:
    """The register's row for one project, reduced to its columns."""
    import csv
    import io
    for row in csv.DictReader(io.StringIO(body.lstrip("﻿"))):
        if (row.get("Project reference") or "").strip() == reference:
            out = [("Published by", "Planning Inspectorate")]
            for col in NSIP_COLUMNS:
                value = " ".join((row.get(col) or "").split())
                if not value or (col == "Applicant name" and not organisation_only(value)):
                    continue
                out.append((col, value))
            return out
    return []


def nsip_page(page: str) -> list[tuple[str, str]]:
    """The project page: its latest update, and the window to register to have
    your say, when one is open."""
    text = clean(re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page))
    out = []
    m = re.search(r"Latest update - (\d{1,2} \w+ \d{4})\s+(.{0,200}?\.)", text)
    if m:
        out.append(("Latest update", f"{m.group(1)} {m.group(2)}"))
    for pattern in (r"This project is at the [\w -]+ stage\.",
                    r"[^.]{0,80}register to have your say[^.]{0,80}?\d{1,2} \w+ \d{4}[^.]{0,20}\.",
                    r"The application is expected to be submitted [^.]+\."):
        m = re.search(pattern, text)
        if m:
            out.append(("Said", m.group(0).strip()))
    return out


NSIP_STAGES = {"pre-application": "pre_application", "acceptance": "acceptance",
               "pre-examination": "pre_examination", "examination": "examination",
               "recommendation": "recommendation", "decision": "decision",
               "post-decision": "post_decision", "withdrawn": "withdrawn"}
#: The permit's status at each stage of the register.
NSIP_STATUS = {"pre_application": "notified", "acceptance": "filed",
               "pre_examination": "under_review", "examination": "under_review",
               "recommendation": "under_review", "withdrawn": "withdrawn"}


# ------------------------------------------------------------------ PEDW

#: PEDW's record keys this reads, from the data its page is drawn with. The
#: appellant's first and last names are not read; the appellant is read only
#: as the organisation the register names.
PEDW_KEYS = ("ticketnumber", "title", "pinswg_appealcasetype", "_pinswg_associatedlpa_value",
             "statuscode", "createdon", "pinswg_projectlocation",
             "pinswg_anticipatedgridreferenceeastingtext",
             "pinswg_anticipatedgridreferencenorthingtext", "_pinswg_appellant_value",
             "pinswg_lpareference", "pinswg_decisiondate", "pinswg_decisionoutcome")
FORMATTED = "@OData.Community.Display.V1.FormattedValue"


def pedw_fields(page: str) -> list[tuple[str, str]]:
    m = re.search(r'(?s)<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page)
    if not m:
        return []
    try:
        props = json.loads(html.unescape(m.group(1)))["props"]["pageProps"]
    except (ValueError, KeyError):
        return []
    found = props.get("searchResultsObj") or {}
    records = []
    for part in ("searchResultsObj",):
        records += (found.get(part) or {}).get("value") or []
    for detail in found.get("searchDetailsObj") or []:
        records += (detail or {}).get("value") or []
    out = [("Published by", "Planning and Environment Decisions Wales")]
    for record in records:
        for key in PEDW_KEYS:
            value = record.get(key + FORMATTED, record.get(key))
            if value in (None, "") or key in dict(out):
                continue
            value = " ".join(str(value).split())
            if key == "_pinswg_appellant_value" and not organisation_only(value):
                continue
            out.append((key, value.split(" ; ")[0]))     # the English, before the Welsh
    banner = ((props.get("messagesObj") or {}).get("value") or [{}])[0].get("description")
    if banner:
        out.append(("Notice", " ".join(banner.split(" ; ")[0].split())))
    return out


PEDW_TYPES = {"national significance": "dns", "significant infrastructure": "dns",
              "called-in": "call_in", "call-in": "call_in", "call in": "call_in",
              "appeal": "appeal"}


# ------------------------------------------------------------------ routing

def case_for(url: str) -> Case | None:
    host, path = urlsplit(url).netloc, urlsplit(url).path
    if host == "www.dpea.scotland.gov.uk" or host.endswith("dpea.scotland.gov.uk"):
        return Case("dpea", url, dpea_fields, publisher="DPEA")
    if host == "acp.planninginspectorate.gov.uk":
        return Case("pins", url, acp_fields, publisher="Planning Inspectorate")
    if host == "appeal-planning-decision.service.gov.uk" and "/appeals/" in path:
        return Case("pins", url, appeal_fields, publisher="Planning Inspectorate")
    if host == "national-infrastructure-consenting.planninginspectorate.gov.uk" \
            and path.startswith("/projects/"):
        return Case("nsip", url, nsip_page, publisher="Planning Inspectorate")
    if host == "planningcasework.service.gov.wales" and "/achos/" in path:
        return Case("pedw", url, pedw_fields,
                    publisher="Planning and Environment Decisions Wales")
    return None


def nsip_reference(url: str) -> str:
    return urlsplit(url).path.rstrip("/").split("/projects/", 1)[-1].split("/")[0]
