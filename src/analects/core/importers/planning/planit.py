"""PlanIt (planit.org.uk): where an application is, and a search that finds
applications (D58, D64).

PlanIt reads every council's portal in the UK and republishes what it finds.
It is an aggregator, cited as one, and two things are read from it:

- **where an application is**: its record's point, for an application whose
  own page gives none. Only its identifier, place and link are kept — its
  records also carry agents' names and addresses, which are not;
- **what a search finds**: every application whose words say "data centre",
  as candidates for a scope (D45c). A hit is a pointer to the council's own
  page, never evidence: a person or an agent reads that page before a site is
  recorded (D57), and what is plainly not a proposal — a condition discharged,
  a non-material amendment, an advert — is excluded by the scope's own rule.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any
from urllib.parse import urlencode, urlsplit

from ...store import clock_date
from .common import PERSON

PLANIT ="https://www.planit.org.uk/api/applics/json"
AREAS = ("https://www.planit.org.uk/api/areas/json?"
         + urlencode({"pg_sz": 500, "select": "area_name,gss_code,long_name,scraper_type,"
                                              "planning_url"}))
#: What is kept of a PlanIt record: which application, where, and its link.
PLANIT_FIELDS = ("uid", "area_name", "location_y", "location_x", "url", "link")

#: PlanIt's name for each Scottish council, by the council portal's host
#: (PlanIt's own area list, `api/areas/json`, read 2026-09-28). A council in
#: England or Wales is looked up in the same list, read once a run (D64).
PLANIT_AREAS = {
    "publicaccess.aberdeencity.gov.uk": "Aberdeen", "upa.aberdeenshire.gov.uk": "Aberdeenshire",
    "planning.angus.gov.uk": "Angus", "publicaccess.argyll-bute.gov.uk": "Argyll",
    "publicaccess.clacks.gov.uk": "Clackmannanshire", "eaccess.dumgal.gov.uk": "Dumfries",
    "idoxwam.dundeecity.gov.uk": "Dundee", "eplanning.east-ayrshire.gov.uk": "East Ayrshire",
    "planning.eastdunbarton.gov.uk": "East Dunbartonshire",
    "pa.eastlothian.gov.uk": "East Lothian", "citydev-portal.edinburgh.gov.uk": "Edinburgh",
    "edevelopment.falkirk.gov.uk": "Falkirk", "planning.fife.gov.uk": "Fife",
    "publicaccess.glasgow.gov.uk": "Glasgow", "wam.highland.gov.uk": "Highland",
    "planning.inverclyde.gov.uk": "Inverclyde",
    "planning-applications.midlothian.gov.uk": "Midlothian",
    "publicaccess.moray.gov.uk": "Moray",
    "www.eplanning.north-ayrshire.gov.uk": "North Ayrshire",
    "eplanning.northlanarkshire.gov.uk": "North Lanarkshire",
    "planningapps.pkc.gov.uk": "Perth", "pl-bs.renfrewshire.gov.uk": "Renfrewshire",
    "eplanning.scotborders.gov.uk": "Scottish Borders",
    "publicaccess.south-ayrshire.gov.uk": "South Ayrshire",
    "publicaccess.southlanarkshire.gov.uk": "South Lanarkshire",
    "pabs.stirling.gov.uk": "Stirling", "planning.westlothian.gov.uk": "West Lothian",
    # the same councils on their other hosts (D66b)
    "eplanning.dumgal.gov.uk": "Dumfries", "publicaccess.eastdunbarton.gov.uk": "East Dunbartonshire",
    "eplanning.north-ayrshire.gov.uk": "North Ayrshire",
}


def planit_url(summary_url: str, reference: str, area: str | None = None) -> str | None:
    area = area or PLANIT_AREAS.get(urlsplit(summary_url).netloc)
    if not area or not reference:
        return None
    return f"{PLANIT}?{urlencode({'id_match': reference, 'auth': area})}"


def planit_rows(body: str, reference: str) -> list[tuple[str, str]]:
    """PlanIt's record for this reference, reduced to where it is."""
    try:
        records = json.loads(body).get("records") or []
    except (ValueError, AttributeError):
        return []
    exact = [r for r in records
             if str(r.get("uid", "")).strip().casefold() == reference.strip().casefold()]
    if len(exact) != 1:
        return []
    rec = exact[0]
    return [(k, str(rec[k])) for k in PLANIT_FIELDS if rec.get(k) not in (None, "")]


# ------------------------------------------------------------------ areas

#: What is kept of PlanIt's list of planning authorities.
AREA_FIELDS = ("area_name", "gss_code", "long_name", "scraper_type", "planning_url")
NATION = {"E": "England", "W": "Wales", "S": "Scotland", "N": "Northern Ireland"}


def area_rows(body: Any) -> list[dict]:
    records = (body or {}).get("records") if isinstance(body, dict) else None
    return [{k: r.get(k) for k in AREA_FIELDS if r.get(k)} for r in records or []
            if r.get("area_name")]


def area_for(areas: list[dict], *, url: str | None = None, name: str | None = None
             ) -> dict | None:
    """An authority in PlanIt's list, by its area name or its portal's address.
    Councils can share a host (every Agile council is on one), so of those on
    the same host, the one whose portal path the address starts with wins."""
    if name:
        return next((a for a in areas if a.get("area_name") == name), None)
    if not url:
        return None
    parts = urlsplit(url)
    best, best_len = None, -1
    for a in areas:
        theirs = urlsplit(a.get("planning_url") or "")
        if theirs.netloc != parts.netloc:
            continue
        shared = len(_common(theirs.path, parts.path))
        if shared > best_len:
            best, best_len = a, shared
    if best is None:
        return None
    same_host = sum(1 for a in areas if urlsplit(a.get("planning_url") or "").netloc
                    == parts.netloc)
    # on a shared host, a match on the host alone is no match
    return best if same_host == 1 or best_len > 1 else None


def _common(a: str, b: str) -> str:
    """The leading path segments two paths share."""
    out = []
    for x, y in zip(a.strip("/").split("/"), b.strip("/").split("/")):
        if x.casefold() != y.casefold():
            break
        out.append(x)
    return "/" + "/".join(out) if out else ""


# ------------------------------------------------------------------ search

#: What is kept of each hit: which application, where it is published, what
#: kind and when — never PlanIt's `other_fields`, which carry agents' names.
HIT_FIELDS = ("name", "uid", "area_name", "app_type", "app_size", "app_state",
              "start_date", "url", "description")
PAGE_SIZE = 300
#: The words that make a hit about a data centre; PlanIt's search is looser.
ABOUT = re.compile(r"\bdata ?cent(re|er)s?\b|\bdatacent(re|er)s?\b", re.I)
#: What is plainly not a proposal, by PlanIt's kind of application or the
#: application's own first words: the scope's `follow_up` rule (D64).
NOT_A_PROPOSAL_TYPES = {"conditions", "advertising", "trees", "heritage", "telecoms"}
NOT_A_PROPOSAL_WORDS = re.compile(
    r"^\s*(details (required|pursuant)|(partial )?discharge|non[- ]material amendment|nma\b|"
    r"approval of details|submission of details|advertisement|display of)", re.I)
FOLLOW_UP = ("not a proposal: a condition discharged, a non-material amendment, an advert, "
             "tree, listed-building or telecoms consent")


def search_url(term: str, since: str, until: str | None = None, page: int = 1) -> str:
    q = {"search": f'"{term}"', "start_date": since, "pg_sz": PAGE_SIZE,
         "select": ",".join(HIT_FIELDS)}
    if until:
        q["end_date"] = until
    if page > 1:
        q["page"] = page
    return f"{PLANIT}?{urlencode(q)}"


def next_search_page(term: str, since: str, until: str | None):
    """PlanIt says how many it found and which it sent; the next page is asked
    for only while there are more."""
    def follow(body: Any) -> str | None:
        if not isinstance(body, dict):
            return None
        sent, total = int(body.get("to") or 0) + 1, int(body.get("total") or 0)
        if sent >= total:
            return None
        return search_url(term, since, until, page=sent // PAGE_SIZE + 1)
    return follow


def hit_rows(body: Any) -> list[dict]:
    """A page of hits, reduced to what is kept. A description that names a
    person by title is not kept at all."""
    records = (body or {}).get("records") if isinstance(body, dict) else None
    out = []
    for r in records or []:
        hit = {k: " ".join(str(r[k]).split()) for k in HIT_FIELDS if r.get(k) not in (None, "")}
        if not hit.get("name"):
            continue
        if PERSON.search(hit.get("description", "")):
            hit.pop("description", None)
            hit["withheld"] = "its description names a person"
        out.append(hit)
    return out


#: A variation of conditions (s73) makes a new permission, and PlanIt files it
#: under "Conditions" too: it stays open (D64b).
VARIATION = re.compile(r"\bs\.?\s?73\b|\bvar(y|iation of) conditions?\b", re.I)


def not_a_proposal(hit: dict) -> str | None:
    """Why a hit is plainly not a proposal, or None."""
    kind = (hit.get("app_type") or "").casefold()
    words = hit.get("description") or ""
    if VARIATION.search(words) and not re.match(r"\s*(nma|non[- ]material)", words, re.I):
        return None
    if kind in NOT_A_PROPOSAL_TYPES:
        return f"PlanIt's kind of application: {hit['app_type']}"
    if NOT_A_PROPOSAL_WORDS.search(words) or (
            kind == "amendment" and re.search(r"non[- ]material", words, re.I)):
        return f"its own words: {words[:60]}"
    return None


def nation_of(hit: dict, areas: list[dict]) -> str | None:
    area = area_for(areas, name=hit.get("area_name"))
    return NATION.get((area or {}).get("gss_code", "?")[:1])


def since_default() -> str:
    return date(clock_date().year - 2, 1, 1).isoformat()
