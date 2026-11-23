"""Slice 38: England and Wales (D64).

The captures under tests/golden/sources/england/ and wales/ are real public
records, reduced to the rows each reader reads, with invented decoys ("Decoy…")
where a real page names people — agents, officers, an applicant who is a
person, an objector, an appellant — so a test can prove they are never read.
The new appeals service's page and the "have your say" wording below are
invented, in the services' own shapes: no data-centre case was on the new
service when this was built.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from analects.core import fetch as fetching
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.planning import records as R
from analects.core.importers.planning.cases import appeal_fields, nsip_page
from analects.core.importers.planning.common import permit_type, status_of
from analects.core.importers.planning.planit import FOLLOW_UP, area_for, hit_rows, not_a_proposal
from analects.core.importers.planning.portals import portal_for, unread_product

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
SESSION = json.loads((GOLDEN / "slice38_england_wales.json").read_text())
SPEC = GOLDEN / "sources" / "england" / "applications.yaml"


def replay(held: dict[str, str]):
    def read(url, t, m):
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    return read


def sites(store, schema):
    """The sites, as research would have left them (the golden session's own)."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    events = {}
    for op in SESSION["ops"]:
        if op.get("op") == "event":
            ev, _, _ = add_event(store, schema.source_types, url=op["source"],
                                 source_type=op["type"], locator=op["locator"],
                                 quote=op["quote"], text=SESSION["documents"][op["document"]],
                                 published_at=op["published_at"])
            events[op["as"]] = ev.id
        elif op.get("op") == "entity":
            add_entity(store, schema, type_name="data_center",
                       from_event=events[op["from"][1:]], fields=op["fields"],
                       rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")


def scopes(store, schema, *, rule: bool = True):
    from analects.core.scopes import channels_from_pack, scope_add
    for nation, name in (("England", "england-data-centres"), ("Wales", "wales-data-centres")):
        scope_add(store, schema, name, type_name="data_center",
                  where=["country=GB", f"region={nation}"], criteria=f"data centres in {nation}",
                  exclusions=[FOLLOW_UP] if rule else [])
        channels_from_pack(store, schema, name)


@pytest.fixture
def uk(monkeypatch, tmp_path, store, schema):
    sites(store, schema)
    scopes(store, schema)
    held = {url: (GOLDEN / path).read_text() for url, path in SESSION["pages"].items()}
    monkeypatch.setattr(fetching, "READER", replay(held))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    return SPEC


def imported(store, schema, path=SPEC):
    return run_import(store, schema, "planning", str(path), published_at="2026-09-10")


def permits(store, schema) -> dict[str, dict]:
    from analects.core.brief import query
    return {str(v.state["permit_number"].current.stored["value"]): {
        p: (v.state[p].current.stored["value"] if p in v.state and v.state[p].current else None)
        for p in ("permit_type", "status", "decision_level", "comments_until", "hearing_at",
                  "nsip_stage", "authority", "objections", "grid_reference")}
        for v in query(store, schema, "permit", [])}


# ------------------------------------------------------------------ the readers


def test_every_portal_and_case_service_is_read(store, schema, uk):
    imported(store, schema)
    got = permits(store, schema)
    assert got["R/2026/0337/FFM"]["status"] == "validated"                   # Atrium
    assert got["R/2026/0337/FFM"]["comments_until"] == "2026-06-26"
    assert got["25/00573/OUT"]["objections"] == 967                           # Idox, England
    assert got["25/00573/OUT"]["comments_until"] == "2026-09-23"
    assert got["78343/APP/2025/719"]["permit_type"] == "hybrid"               # Ocella
    assert got["78343/APP/2025/719"]["comments_until"] == "2025-05-02"
    assert got["P/00072/139"]["permit_type"] == "reserved_matters"            # Agile
    assert got["P/00072/139"]["decision_level"] == "delegated"
    assert got["P/25/247/HYB"]["status"] == "granted"                         # "Conditional Consent"
    assert got["APP/J0350/W/25/3366043"] == {**got["APP/J0350/W/25/3366043"],
                                             "status": "granted", "decision_level": "inspector",
                                             "hearing_at": "2025-10-14"}
    assert got["EN0110030"]["nsip_stage"] == "pre_application"
    assert got["EN0110030"]["decision_level"] == "secretary_of_state"
    assert got["CAS-05134-C8C9N9"]["permit_type"] == "dns"
    assert got["CAS-05134-C8C9N9"]["decision_level"] == "welsh_ministers"


def test_nobody_named_on_a_page_reaches_the_graph(store, schema, uk):
    imported(store, schema)
    for table, in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in store.db.execute(f"SELECT * FROM {table}"):
            text = " ".join(str(v) for v in row if isinstance(v, (str, int)))
            assert "decoy" not in text.casefold(), (table, text[:200])
    from analects.core.sources import capture_text
    for cap in store.query("SELECT source_id, sha FROM captures"):
        text = (capture_text(store, cap.source_id, cap.sha) or "").casefold()
        assert "decoy" not in text and "case officer" not in text


def test_a_page_is_captured_in_its_own_words(store, schema, uk):
    """Each portal keeps its own labels: the quote says what the page says."""
    from analects.core.sources import capture_text
    imported(store, schema)
    texts = [capture_text(store, c.source_id, c.sha) or ""
             for c in store.query("SELECT source_id, sha FROM captures")]
    assert any("Date Received: 08/05/2026" in t for t in texts)               # Atrium, div skin
    assert any("Consult Expiry Date: 10 April 2026" in t for t in texts)      # the third skin
    assert any("levelOfDecisionDescription: Delegated" in t for t in texts)  # Agile's keys


def test_an_applicant_is_read_only_as_an_organisation(store, schema, uk):
    imported(store, schema)
    names = {r.name for r in store.query(
        "SELECT json_extract(value,'$.value') AS name FROM claims WHERE property='name' "
        "AND entity_id IN (SELECT id FROM entities WHERE type='organisation')")}
    assert "VDC CWL4 Limited" in names and "Amazon Data Services UK Limited" in names
    assert "Slough Holdings UK Limited" in names and "GCRE Limited" in names
    # "…Limited & Sembcorp Utilities UK" does not end as a company does: not read
    assert not any("Sembcorp" in n for n in names)


def test_a_portal_with_no_reader_is_said_never_guessed(store, schema, uk):
    result = imported(store, schema)
    assert any("no reader for Arcus" in (o.detail or "") for o in result.records)
    assert portal_for("https://development.wiltshire.gov.uk/pr/s/planning-application/x") is None
    assert unread_product("https://x.gov.uk/NECSWS/ES/Presentation").startswith("NEC")


def test_the_kind_comes_from_the_reference_then_the_words():
    assert permit_type("25/00573/OUT") == "outline"
    assert permit_type("P/25/247/HYB") == "hybrid"
    assert permit_type("26/1187/REM") == "reserved_matters"
    assert permit_type("78343/APP/2025/719", "", "Hybrid planning application for a …") == "hybrid"
    assert permit_type("P/00072/139", "Reserved Matters Application") == "reserved_matters"
    assert permit_type("12345", "Householder") == "other"
    # a Scottish reference reads as before
    assert permit_type("P/26/0237/FUL") == "planning_permission"
    assert permit_type("25/04239/PPP") == "ppp"


def test_a_welsh_consent_and_an_ocella_approval_are_grants():
    assert status_of({}, "hybrid", status="Decided", decision="Conditional Consent") == "granted"
    assert status_of({}, "hybrid", status="Approval", decision="Approval") == "granted"
    assert status_of({}, "outline", status="Valid", decision="-") == "validated"


def test_an_answer_to_a_screening_or_scoping_request_grants_nothing():
    # Durham asks for a screening opinion "in respect of a Reserved Matters submission"
    kind = permit_type("SCR/24/00013", "", "Request for Screening Opinion in respect of a "
                       "Reserved Matters submission for the development of a Data Centre")
    assert kind == "eia_screening"
    assert status_of({}, kind, status="Decided", decision="EIA Not Required") == "determined"
    # Greenwich files a scoping request under /EIA, and "approves" it (D66c)
    kind = permit_type("26/2370/EIA", "", "Request for an Environmental Impact Assessment "
                       "Scoping Opinion under Regulation 15")
    assert kind == "eia_scoping"
    assert status_of({}, kind, status="Decided", decision="Approve") == "determined"
    # Stockport's reference and proposal don't say; the decision does
    kind = permit_type("DC/088924", "", "Demolition and redevelopment … and the erection of "
                       "an approx 26,873sqm data centre")
    assert kind == "other"
    assert status_of({}, kind, status="Decided", decision="EIA Not Required") == "determined"
    # a full application that is approved is still granted
    assert permit_type("26/2371/EIA") == "planning_permission"
    assert status_of({}, "planning_permission", status="Decided", decision="Approve") == "granted"


def summary_page(*rows):
    """An Idox summary tab, as the reader keeps it. Invented council and site."""
    from analects.core.importers import Dataset
    url = "https://pa.invented.gov.uk/online-applications/applicationDetails.do?keyVal=X"
    data = Dataset(text="\n".join(f"{k}: {v}" for k, v in rows), url=url,
                   source_type="official_record", rows=list(rows))
    record = R.summary(data, {"site": "Invented site", "observed": "2026-09-10",
                              "portal": "idox", "base": url, "authority": "Invented Council",
                              "authority_quoted": True})
    return {(o["entity"], o["property"]): o for o in record.ops if o["op"] == "claim"}


def test_a_withdrawn_request_is_withdrawn_not_determined():
    # Havering's Ocella page: a scoping request, "Status: Withdrawn", and a date it closed
    assert status_of({}, "eia_scoping", status="Withdrawn", decision="") == "withdrawn"
    assert status_of({}, "planning_permission", status="Decided",
                     decision="Withdrawn by applicant") == "withdrawn"
    assert status_of({}, "planning_permission", status="Decided", decision="Approve") == "granted"


def test_a_decision_is_dated_by_the_day_it_was_decided():
    granted = summary_page(("Reference", "INV/26/0001/FUL"), ("Proposal", "A data centre"),
                           ("Status", "Decided"), ("Decision", "GRANT PLANNING PERMISSION"),
                           ("Decision Issued Date", "Thu 29 Oct 2026"))
    assert granted[("$permit", "status")]["value"] == "granted"
    assert granted[("$permit", "status")]["valid_from"] == "2026-10-29"
    undated = summary_page(("Reference", "INV/26/0002/FUL"), ("Proposal", "A data centre"),
                           ("Status", "Decided"), ("Decision", "Approve"))
    assert "valid_from" not in undated[("$permit", "status")]


def test_a_neighbours_consultation_does_not_name_the_deciding_council():
    # North Tyneside's 26/00944/ADJLPA is it being consulted on Northumberland's scheme
    adj = summary_page(("Reference", "26/00944/ADJLPA"),
                       ("Proposal", "Consultation on outline planning permission"))
    assert ("$site", "planning_authority") not in adj
    worded = summary_page(("Reference", "INV/26/0003"),
                          ("Proposal", "OUT OF BOROUGH CONSULTATION FROM INVENTED COUNCIL"))
    assert ("$site", "planning_authority") not in worded
    # Ealing's reference runs on, and its note comes at the end of the proposal
    noted = summary_page(("Reference", "233930CONS"),
                         ("Proposal", "Outline planning permission for a data centre. "
                                      "(Out of Borough Consultation by an invented borough)"))
    assert ("$site", "planning_authority") not in noted
    own = summary_page(("Reference", "INV/26/0004/OUT"), ("Proposal", "A data centre"))
    assert own[("$site", "planning_authority")]["value"] == "Invented Council"


def test_dumfries_and_galloways_assessment_stage_is_under_review():
    # an undecided application on Dumfries and Galloway's portal (D57b)
    assert status_of({}, "ppp", status="Assessment Stage", decision="") == "under_review"


# ------------------------------------------------------------------ national cases

APPEAL = """<html><body><main>
<h1>Appeal open for comment <strong class="govuk-tag">Started</strong></h1>
<dl class="govuk-summary-list">
<div><dt>Appeal reference</dt><dd>6099001</dd></div>
<div><dt>Appeal type</dt><dd>Planning appeal</dd></div>
<div><dt>Appeal procedure</dt><dd>Inquiry</dd></div>
<div><dt>Appeal site</dt><dd>1 Decoy Lane, Invented Town</dd></div>
<div><dt>Applicant</dt><dd>Decoy Appellantperson</dd></div>
<div><dt>Local planning authority</dt><dd>Invented District Council</dd></div>
<div><dt>Application number</dt><dd>INV/26/0001/OUT</dd></div>
</dl>
<p>You can comment on this appeal until 11:59pm on 14 October 2026.</p>
<p>The inquiry will start on 3 November 2026.</p>
</main></body></html>"""


def test_an_appeal_on_the_new_service_is_read_without_its_appellant():
    from analects.core.importers import Dataset
    rows = appeal_fields(APPEAL)
    assert "Applicant" not in dict(rows) and "Appeal site" not in dict(rows)
    data = Dataset(text="\n".join(f"{k}: {v}" for k, v in rows),
                   url="https://appeal-planning-decision.service.gov.uk/comment-planning-appeal/"
                       "appeals/6099001", source_type="official_record", rows=rows)
    case, follows = R.pins(data, {"site": "Invented site", "observed": "2026-09-10"})
    claims = {o["property"]: o["value"] for o in case.ops if o["op"] == "claim"}
    assert claims["comments_until"] == "2026-10-14" and claims["hearing_at"] == "2026-11-03"
    assert claims["decision_level"] == "inspector" and claims["status"] == "appealed"
    assert follows.ops[0]["fields"] == {"permit_number": "INV/26/0001/OUT"}
    assert "decoy" not in data.text.casefold()


def test_a_called_in_case_is_the_secretary_of_states():
    from analects.core.importers import Dataset
    rows = [("Reference", "APP/Z9999/V/26/3000001"), ("Case Type", "Called-in Application"),
            ("Start Date", "01 Sep 2026")]
    data = Dataset(text="x", url="https://acp.planninginspectorate.gov.uk/ViewCase.aspx?caseid=1",
                   source_type="official_record", rows=rows)
    [case] = R.pins(data, {"site": "Invented site", "observed": "2026-09-10"})
    claims = {o["property"]: o["value"] for o in case.ops if o["op"] == "claim"}
    assert case.ops[1]["fields"]["permit_type"] == "call_in"
    assert claims["decision_level"] == "secretary_of_state" and claims["status"] == "recalled"


def test_registering_to_have_your_say_is_a_deadline():
    page = ("<main><p>Latest update - 1 October 2026</p><p>The application was accepted.</p>"
            "<p>You can register to have your say on this project until 11:59pm on "
            "12 November 2026.</p></main>")
    from analects.core.importers import Dataset
    rows = nsip_page(page)
    data = Dataset(text="\n".join(f"{k}: {v}" for k, v in rows), url="u",
                   source_type="official_record", rows=rows)
    record = R.nsip(data, {"reference": "EN0110099", "tab": "nsip_page",
                           "observed": "2026-10-02"})
    assert record.ops[0]["property"] == "comments_until"
    assert record.ops[0]["value"] == "2026-11-12"


# ------------------------------------------------------------------ the search


def test_a_search_records_candidates_never_claims(store, schema, uk):
    from analects.core.scopes import candidate_list
    imported(store, schema)
    england = {c["name"]: c for c in candidate_list(store, "england-data-centres")}
    wales = {c["name"]: c for c in candidate_list(store, "wales-data-centres")}
    assert england["Thurrock/25/00573/OUT"]["disposition"] == "matched"
    assert "is held for it" in england["Thurrock/25/00573/OUT"]["why"]
    assert england["Windsor/25/02701/CONDIT"]["disposition"] == "excluded"
    assert england["Windsor/25/02701/CONDIT"]["rule"] == FOLLOW_UP
    assert england["Bucks/PL/25/2076/OA"]["disposition"] == "open"
    assert wales["Newport/25/0379"]["disposition"] == "open"       # an s73 variation
    assert wales["Newport/24/0585"]["disposition"] == "excluded"   # a non-material amendment
    assert not any("Falkirk" in n for n in {**england, **wales})    # Scotland: only counted
    assert wales["Cardiff/26/00109/HYB"]["fields"]["planning_authority"] == "Cardiff Council"
    # PlanIt's hits are pointers: nothing it says is a claim
    assert not store.query("SELECT 1 FROM events e JOIN sources s ON s.id=e.source_id "
                           "WHERE s.url LIKE '%planit.org.uk/api/applics/json?search%'")


def test_a_search_again_finds_nothing_new(store, schema, uk):
    imported(store, schema)
    result = imported(store, schema)
    lines = [d for d in result.derived if d.get("search") == "england-data-centres"]
    assert lines and lines[0].get("seen before") == 5


def test_a_scope_must_declare_the_rule_a_search_excludes_by(monkeypatch, tmp_path, store,
                                                            schema):
    sites(store, schema)
    scopes(store, schema, rule=False)
    held = {url: (GOLDEN / path).read_text() for url, path in SESSION["pages"].items()}
    monkeypatch.setattr(fetching, "READER", replay(held))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    with pytest.raises(ImportFailed, match="does not exclude what is plainly not a proposal"):
        imported(store, schema)


def test_what_is_plainly_not_a_proposal():
    assert not_a_proposal({"app_type": "Conditions", "description": "Discharge of Condition 9"})
    assert not_a_proposal({"app_type": "Amendment",
                           "description": "NMA APPLICATION TO VARY CONDITION 1"})
    assert not_a_proposal({"app_type": "Conditions",
                           "description": "S73 APPLICATION TO VARY CONDITIONS 1"}) is None
    assert not_a_proposal({"app_type": "Amendment",
                           "description": "LAWFUL DEVELOPMENT CERTIFICATE (EXISTING)"}) is None
    assert not_a_proposal({"app_type": "Outline", "description": "a data centre campus"}) is None


def test_a_hit_that_names_a_person_keeps_no_words():
    [hit] = hit_rows({"records": [{"name": "Invented/26/0001", "uid": "26/0001",
                                    "description": "Data centre for Mr Decoy Person",
                                    "other_fields": {"agent_name": "Mr Decoy Agent"}}]})
    assert "description" not in hit and "other_fields" not in hit
    assert hit["withheld"] == "its description names a person"


def test_a_council_on_a_shared_host_is_found_by_its_path():
    areas = [{"area_name": "Slough",
              "planning_url": "https://planning.agileapplications.co.uk/slough/search/"},
             {"area_name": "Other",
              "planning_url": "https://planning.agileapplications.co.uk/other/search/"}]
    got = area_for(areas, url="https://planning.agileapplications.co.uk/slough/application-details/1")
    assert got["area_name"] == "Slough"
    assert area_for(areas, url="https://planning.agileapplications.co.uk/") is None


def test_a_council_is_read_from_the_wam_skin_and_a_bare_idox_heading():
    """D66b: Highland's WAM skin names its council only in its header; East
    Lothian's summary has no table, only its heading. Both invented, in their shapes."""
    from analects.core.importers.planning.portals import Idox, heading, publisher
    wam = ("<div id='headertitle'><span><a href='https://council.example/' title='home'>"
           "The Invented Council</a></span></div><table><tr><th>Reference</th>"
           "<td>26/00001/FUL</td></tr></table>")
    assert publisher(wam) == "The Invented Council"
    bare = ("<div class=\"addressCrumb\"> <span class=\"caseNumber\"> 26/00002/SCR </span> "
            "<span class=\"divider1\">|</span> <span class=\"description\"> Invented data "
            "centre </span> <span class=\"divider2\">|</span> <span class=\"address\"> Land "
            "at Invented Farm </span> </div>")
    rows = dict(heading(bare))
    assert Idox().reference(rows, "") == "26/00002/SCR"
    assert Idox().value(rows, "proposal") == "Invented data centre"


def test_north_lincolnshires_portal_is_read_without_its_comments():
    """D66b: one page, a table of labelled cells, then documents and comments;
    the comments name who wrote in and are never read. Invented, in its shape."""
    from analects.core.importers.planning.portals import NorthLincs, northlincs_rows
    cell = "<td class='x' data-flux-cell> {} </td>"
    page = ("<table>" + "".join(f"<tr>{cell.format(k)}{cell.format(v)}</tr>" for k, v in (
        ("Reference", "PA/2026/1"), ("Proposed development", "An invented data centre"),
        ("Date valid", "2 March 2026"), ("Decision", "-"),
        ("Consultation end date", "6 October 2026"),
        ("Grid reference", "<div>505517, 413248 <a>Open google map</a></div>"),
        ("Case officer", "Decoy Officer"), ("Contact email", "decoy@council.example")))
        + "</table><h2>Documents</h2><h2>Comments</h2><table>"
        + cell.format("Decoy Objector") + "</table>")
    url = "https://apps.northlincs.gov.uk/application/pa-2026-1"
    portal = portal_for(url)
    assert isinstance(portal, NorthLincs)
    rows = dict(northlincs_rows(page, portal))
    assert portal.reference(rows, url) == "PA/2026/1"
    assert (portal.value(rows, "easting"), portal.value(rows, "northing")) == ("505517", "413248")
    assert "Decision" not in rows                      # a dash is no decision
    assert "decoy" not in json.dumps(rows).casefold()


# ------------------------------------------------------------------ fetching


def test_agile_is_asked_with_its_council_named_in_headers():
    url, headers = fetching._asked_as(
        "https://planningapi.agileapplications.co.uk/api/application/53241#client=SLOUGH")
    assert url == "https://planningapi.agileapplications.co.uk/api/application/53241"
    assert headers["x-client"] == "SLOUGH" and headers["x-product"] == "CITIZENPORTAL"
    assert fetching._asked_as("https://example.org/a#b") == ("https://example.org/a", {})


def test_a_register_disclaimer_is_agreed_to_on_its_own_host_only(monkeypatch):
    sent = []

    class Opener:
        def open(self, request, timeout=None):
            sent.append((request.full_url, request.data))

            class Response:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self, n=-1): return b""
            return Response()
    monkeypatch.setattr(fetching, "_opener", lambda: Opener())
    page = ('<form method="post" action="/Disclaimer/AcceptDisclaimer">'
            '<input type="hidden" name="returnURL" value="/Planning/Display?x=1" />'
            '<input name="__RequestVerificationToken" type="hidden" value="tok" /></form>')
    assert fetching._agree("https://council.example/Disclaimer?returnURL=x", page, 10)
    assert sent[0][0] == "https://council.example/Disclaimer/AcceptDisclaimer"
    assert b"__RequestVerificationToken=tok" in sent[0][1]
    elsewhere = '<form method="post" action="https://other.example/Disclaimer/Accept"></form>'
    assert not fetching._agree("https://council.example/Disclaimer", elsewhere, 10)
    assert not fetching._agree("https://council.example/Planning/Display", page, 10)


# ------------------------------------------------------------------ the site


@pytest.mark.parametrize("scope,appeals", [("england-data-centres", "the Planning Inspectorate"),
                                           ("wales-data-centres",
                                            "Planning and Environment Decisions Wales")])
def test_a_site_for_england_or_wales_speaks_of_its_own_government(store, schema, uk, tmp_path,
                                                                   scope, appeals):
    from analects.core.site import build_site
    imported(store, schema)
    dest = tmp_path / scope
    build_site(store, schema, dest, scope=scope)
    pages = {p.name: p.read_text() for p in dest.rglob("*.html")}
    assert appeals in pages["index.html"]
    for name, text in pages.items():
        assert "Scottish" not in text and "Holyrood" not in text, name
    assert "not read yet" in pages["representatives.html"]


def test_a_site_links_each_source_as_written_and_each_application_to_its_site(
        store, schema, uk, tmp_path):
    """analects keeps a source's address without its `www.` so two copies of one page are
    one source; a link must still open, so it is printed as it was written."""
    from analects.core.site import build_site
    imported(store, schema)
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    text = "".join(p.read_text() for p in dest.rglob("*.html"))
    assert "href='https://www.planit.org.uk/planapplic/Redcar/R/2026/0337/FFM/'" in text
    assert "href='https://planit.org.uk/planapplic/" not in text
    for page in (dest / "application").glob("*.html"):
        assert "href='../site/" in page.read_text(), page.name


def test_a_uk_site_is_one_site_in_sections_each_speaking_of_its_own_government(
        store, schema, uk, tmp_path):
    """A scope over England, Scotland and Wales is one site in three sections (D66f)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    imported(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/plans",
                         source_type="press_release", locator="p.1",
                         quote="A data centre is planned at Invented Moss.",
                         text="A data centre is planned at Invented Moss.",
                         published_at="2026-09-01")
    add_entity(store, schema, type_name="data_center", from_event=ev.id,
               fields={"name": "Invented Moss data centre", "country": "GB",
                       "region": "Scotland"}, rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    index = (dest / "index.html").read_text()
    assert re.findall(r"<h2 id='(\w+)'>", index) == ["england", "scotland", "wales"]
    assert "<h1>UK data centres</h1>" in index
    england, scotland = index.split("<h2 id='scotland'>")[0], index.split("<h2 id='scotland'>")[1]
    assert "the Planning Inspectorate" in england.split("<h2 id='england'>")[1]
    assert "Invented Moss" in scotland.split("<h2 id='wales'>")[0]
    assert "Invented Moss" not in england
    for page in (dest / "site").glob("*.html"):
        text = page.read_text()
        if "Invented Moss" not in text:
            assert "Scottish" not in text and "Holyrood" not in text, page.name
    reps = (dest / "representatives.html").read_text()
    assert "At Holyrood" in reps and "For England and Wales" in reps


def test_a_sectioned_site_counts_the_runs_of_its_sections_by_the_packs_own_property(
        store, schema, uk, tmp_path, monkeypatch):
    """A pack that sections by `country`, not `region`, still has its sections'
    working scopes found, and their runs counted in what the site cost (D66f)."""
    import json
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.usage import usage_add
    from analects.packs.loader import PlaceWords, SiteSpec
    from .test_usage import CLI_RUN
    imported(store, schema)
    monkeypatch.setattr(schema, "site", lambda: SiteSpec(
        section_by="country", section_label="Country",
        places={"GB": PlaceWords(appeals="the national appeals bodies", direction="A direction")}))
    scope_add(store, schema, "gb-in-england", type_name="data_center",
              where=["region=England"], criteria="data centres in England, by country")
    usage_add(store, schema, "england-data-centres", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="a research run over England")
    dest = tmp_path / "gb"
    build_site(store, schema, dest, scope="gb-in-england")
    assert json.loads((dest / "site.json").read_text())["footprint"]["runs"] == 1


def test_a_run_kept_local_is_not_counted_in_what_a_public_site_cost(store, schema, uk,
                                                                     tmp_path):
    """A run disclosed on a section's scope, kept local, never reaches the public
    cost page of the site over it (D66, D66f)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.usage import check_usage, record_usage
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    record_usage(store, "england-data-centres", check_usage(CLI_RUN),
                 changeset_id=store.open_changeset(), who=store.current_who(),
                 label="a run over a private list", local_only=True)
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    assert "a run over a private list" not in (dest / "methods.html").read_text()

def test_a_site_shows_forecasts_who_accepted_its_values_and_where_to_correct_them(
        store, schema, uk, tmp_path):
    """A figure only forecast is shown, marked; the site says who let each value
    through; and a reader is told where to send a correction (D66g)."""
    import csv
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    ev, _, _ = add_event(store, schema.source_types, url="https://teesside.example/news",
                         source_type="press_release", locator="p.2",
                         quote="The campus will draw up to 240 MW from the grid.",
                         text="The campus will draw up to 240 MW from the grid.",
                         published_at="2026-09-02")
    add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw="240 MW",
              from_event=ev.id, kind="projection")
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres",
               contact="corrections@example.org")
    index = (dest / "index.html").read_text()
    assert "240 <span class='chip'>forecast</span>" in index
    assert "forecast for 1 more" in index
    rows = list(csv.DictReader((dest / "sites.csv").open()))
    assert [r["grid_capacity_mw_forecast"] for r in rows if r["name"].startswith("Wilton")] \
        == ["240"]
    for page in dest.rglob("*.html"):
        assert "mailto:corrections@example.org" in page.read_text(), page.name
    made = (dest / "methods.html").read_text()
    assert "<h1>How it was made</h1>" in made and "Who accepted what" in made
    assert re.search(r"<b>\d+</b> \(\d+%\) were read by an importer", made)
    bare = tmp_path / "bare"
    assert build_site(store, schema, bare, scope="england-data-centres")["contact"] is None
    assert "Found something wrong" not in (bare / "index.html").read_text()


def test_a_run_on_a_sweep_kept_local_is_not_counted_either(store, schema, uk, tmp_path):
    """A sweep made local after the fact keeps its runs local too (D66)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.store import utcnow
    from analects.core.usage import check_usage, record_usage
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    store.db.execute("INSERT INTO sweeps(id, scope, checked, actor, surface, created_at, "
                     "local_only) VALUES ('sw_private', 'england-data-centres', '[]', "
                     "'agent', 'cli', ?, 1)", (utcnow(),))
    record_usage(store, "england-data-centres", check_usage(CLI_RUN),
                 changeset_id=store.open_changeset(), who=store.current_who(),
                 sweep_id="sw_private", label="a sweep of a private list")
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    assert "a sweep of a private list" not in (dest / "methods.html").read_text()


def test_a_run_disclosed_on_a_private_sweeps_changeset_is_not_counted(store, schema, uk,
                                                                       tmp_path):
    """A run disclosed against a local-only sweep's changeset is that sweep's (D66)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.store import utcnow
    from analects.core.usage import check_usage, record_usage
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    store.db.execute("INSERT INTO sweeps(id, scope, checked, actor, surface, created_at, "
                     "local_only, changeset_id) VALUES ('sw_private', 'england-data-centres', "
                     "'[]', 'agent', 'cli', ?, 1, 'cs_private')", (utcnow(),))
    record_usage(store, "england-data-centres", check_usage(CLI_RUN),
                 changeset_id=store.open_changeset(), who=store.current_who(),
                 about="cs_private", label="a run on a private sweep's changeset")
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    assert "a run on a private sweep" not in (dest / "methods.html").read_text()


def test_a_public_sweeps_run_counts_though_a_private_sweep_shares_its_changeset(
        store, schema, uk, tmp_path):
    """A sweep over public and local-only channels is two sweeps on one changeset;
    the public one's run is counted (D66)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.store import utcnow
    from analects.core.usage import check_usage, record_usage
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    for sid, local in (("sw_public", 0), ("sw_private", 1)):
        store.db.execute("INSERT INTO sweeps(id, scope, checked, actor, surface, created_at, "
                         "local_only, changeset_id) VALUES (?, 'england-data-centres', '[]', "
                         "'agent', 'cli', ?, ?, 'cs_both')", (sid, utcnow(), local))
    record_usage(store, "england-data-centres", check_usage(CLI_RUN),
                 changeset_id=store.open_changeset(), who=store.current_who(),
                 sweep_id="sw_public", about="cs_both", label="a public sweep's run")
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    assert "a public sweep&#x27;s run" in (dest / "methods.html").read_text()


def test_an_anchored_site_counts_no_run_made_over_other_sites(store, schema, uk, tmp_path):
    """A scope narrowed by an anchor is not the sum of the nations' scopes: their
    runs, over other developers' sites, are not its cost (D66f)."""
    from analects.core.relations import add_relation
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.usage import usage_add
    from analects.core.writes import merge
    from .test_usage import CLI_RUN
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    [org] = store.query("SELECT e.id FROM entities e WHERE e.type = 'organisation' LIMIT 1")
    ev, _, _ = add_event(store, schema.source_types, url="https://teesside.example/dev",
                         source_type="press_release", locator="p.1",
                         quote="Wilton is developed by the company.",
                         text="Wilton is developed by the company.", published_at="2026-09-05")
    add_relation(store, schema, subject=site.id, edge="developer", object_=org.id,
                 from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "one-developer", type_name="data_center", where=["country=GB"],
              anchor=org.id, anchor_edges=["developer"], criteria="one developer's sites")
    usage_add(store, schema, "england-data-centres", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="a run over every English site")
    dest = tmp_path / "dev"
    build_site(store, schema, dest, scope="one-developer")
    assert "a run over every English site" not in (dest / "methods.html").read_text()


def test_a_section_scope_is_found_however_its_clauses_are_spaced(store, schema, uk,
                                                                   tmp_path):
    import json
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.usage import usage_add
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "england-spaced", type_name="data_center",
              where=["country = gb", "region = england"], criteria="England, spaced")
    scope_add(store, schema, "uk-data-centres", type_name="data_center",
              where=["country=GB"], criteria="data centres in the UK")
    usage_add(store, schema, "england-spaced", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="a run over England, spaced")
    dest = tmp_path / "uk"
    build_site(store, schema, dest, scope="uk-data-centres")
    assert "a run over England, spaced" in (dest / "methods.html").read_text()

def test_a_revised_forecast_is_the_one_shown(store, schema, uk, tmp_path):
    """Two forecasts for one figure: the later one is the developer's word now."""
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    # said in the first quarter for 2030, then revised in July for 2029: July's is the
    # word now, however precisely each source is dated
    for day, mw, by in (("2026-Q1", "100 MW", "2030-01-01"),
                        ("2026-07-01", "240 MW", "2029-01-01")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{day}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw up to {mw} from the grid.",
                             text=f"The campus will draw up to {mw} from the grid.",
                             published_at=day)
        add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw=mw,
                  from_event=ev.id, kind="projection", valid_from=by)
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "240 <span class='chip'>forecast</span>" in (dest / "index.html").read_text()


def test_the_values_counted_as_quoted_are_the_values_a_page_quotes(store, schema, uk, tmp_path):
    """How it was made counts what the pages quote, not every row they read (D66g)."""
    from analects.core.site import build_site
    imported(store, schema)
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    made = (dest / "methods.html").read_text()
    total = int(re.search(r"Of the ([\d,]+) values quoted", made).group(1).replace(",", ""))
    quotes = sum(p.read_text().count("<blockquote>")
                 for d in ("site", "application") for p in (dest / d).glob("*.html"))
    assert 0 < total <= quotes


def test_a_merge_with_no_recorded_reviewer_is_not_put_down_to_an_agent(store, schema, uk,
                                                                        tmp_path):
    """A CLI merge with no --by records actor 'unknown': the site must not say an
    AI agent accepted it (D66g)."""
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    ev, _, _ = add_event(store, schema.source_types, url="https://teesside.example/jobs",
                         source_type="press_release", locator="p.3",
                         quote="The campus will employ 150 people.",
                         text="The campus will employ 150 people.", published_at="2026-09-03")
    claim = add_claim(store, schema, entity_id=site.id, prop="jobs_operational", raw="150",
                      from_event=ev.id, kind="projection").id
    merge(store, [claim], schema=schema)
    assert store.query("SELECT actor FROM reviews WHERE target_id=?", (claim,))[0].actor \
        == "unknown"
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    made = (dest / "methods.html").read_text()
    assert "by an AI agent" not in made
    assert "one at a time" not in made     # the queue is used in bulk too


def test_a_section_anchor_keeps_a_non_latin_name():
    from analects.core.site import anchor
    assert anchor("Northern Ireland") == "northern-ireland"
    assert anchor("東京都") and anchor("東京都") != anchor("大阪府")


def test_a_section_scope_is_found_whatever_order_its_list_is_in(store, schema, uk, tmp_path):
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.usage import usage_add
    from .test_usage import CLI_RUN
    imported(store, schema)
    scope_add(store, schema, "two-countries", type_name="data_center",
              where=["country in [GB, US]"], criteria="GB and US")
    scope_add(store, schema, "england-listed", type_name="data_center",
              where=["country in [US, GB]", "region=England"], criteria="England, listed")
    usage_add(store, schema, "england-listed", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="a run over England, listed")
    dest = tmp_path / "two"
    build_site(store, schema, dest, scope="two-countries")
    assert "a run over England, listed" in (dest / "methods.html").read_text()

def test_a_site_with_no_applications_counts_only_what_it_quotes(store, schema, uk, tmp_path):
    """A scope no planning record follows has no developer's-figures table, so
    nothing in it is counted as quoted (D66g)."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://operator.example/moss",
                         source_type="press_release", locator="p.1",
                         quote="Invented Moss will employ 40 people.",
                         text="Invented Moss will employ 40 people.", published_at="2026-09-01")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Moss data centre", "country": "GB",
                              "region": "Scotland"}, rejected_candidates="none").id
    for kind in ("stated", "projection"):
        add_claim(store, schema, entity_id=site, prop="jobs_operational", raw="40",
                  from_event=ev.id, kind=kind)
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "moss", type_name="data_center", ids=[site],
              criteria="one site, no applications")
    dest = tmp_path / "moss"
    build_site(store, schema, dest, scope="moss")
    made = (dest / "methods.html").read_text()
    total = int(re.search(r"Of the ([\d,]+) values quoted", made).group(1).replace(",", ""))
    quotes = sum(p.read_text().count("<blockquote>") for p in (dest / "site").glob("*.html"))
    assert 0 < total <= quotes

def test_the_research_prompt_says_to_read_through_kg_when_kg_may_fetch(store, schema, uk,
                                                                       tmp_path):
    """The default research prompt carries the reading rule, as the briefs do (D64c)."""
    from analects.core.config import load_config
    from analects.core.research import research_prompt
    imported(store, schema)
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    prompt = research_prompt(store, schema, "england-data-centres", cfg=load_config())
    assert any("analects read" in line for line in prompt["answer"])
    (tmp_path / "analects.yaml").write_text("fetch: off\n")
    prompt = research_prompt(store, schema, "england-data-centres", cfg=load_config())
    assert not any("analects read" in line for line in prompt["answer"])


def test_a_revision_given_as_a_range_is_not_undercut_by_an_older_figure(store, schema, uk,
                                                                          tmp_path):
    """A later forecast given as a range is still the latest: the older single
    figure is not shown in its place (D66g)."""
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    for day, raw in (("2026-01-01", "100 MW"), ("2026-07-01", "200-240 MW")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/r{day}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw {raw} from the grid.",
                             text=f"The campus will draw {raw} from the grid.",
                             published_at=day)
        add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw=raw,
                  from_event=ev.id, kind="projection")
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "100 <span class='chip'>forecast</span>" not in (dest / "index.html").read_text()


def test_a_forecast_kept_local_in_part_still_stands_on_its_public_evidence(store, schema,
                                                                            uk, tmp_path):
    from analects.core.bundles import keep_local
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    private = None
    for day, mw, where in (("2026-01-01", "100 MW", "a"), ("2026-07-01", "240 MW", "b"),
                           ("2026-08-01", "240 MW", "c")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{where}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw up to {mw} from the grid.",
                             text=f"The campus will draw up to {mw} from the grid.",
                             published_at=day)
        private = add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw=mw,
                            from_event=ev.id, kind="projection").id
    merge(store, all_=True, schema=schema, policy="auto")
    keep_local(store, [private], why="an invented private corroboration")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "240 <span class='chip'>forecast</span>" in (dest / "index.html").read_text()


def test_a_correction_page_address_is_linked_as_a_page():
    from analects.core.site import write_to
    link = write_to("https://example.org/contact?to=team@example.org")
    assert "href='https://example.org/contact?to=team@example.org'" in link
    assert "mailto:" not in link


def test_a_forecast_kept_local_never_lends_its_number_to_a_public_range(store, schema, uk,
                                                                         tmp_path):
    from analects.core.bundles import keep_local
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    made = {}
    for day, raw, where in (("2026-06-01", "220 MW", "private"),
                            ("2026-07-01", "200-240 MW", "public")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{where}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw {raw} from the grid.",
                             text=f"The campus will draw {raw} from the grid.",
                             published_at=day)
        made[where] = add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw",
                                raw=raw, from_event=ev.id, kind="projection").id
    merge(store, all_=True, schema=schema, policy="auto")
    keep_local(store, [made["private"]], why="an invented private figure")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    # the front page's tables and totals, and the downloads, read the forecast (D66g)
    written = "".join((dest / f).read_text() for f in ("index.html", "sites.csv",
                                                       "sites.geojson"))
    assert "220" not in written


def test_a_current_range_is_not_undercut_by_an_older_forecast(store, schema, uk, tmp_path):
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    for day, raw, kind in (("2026-01-01", "100 MW", "projection"),
                           ("2026-07-01", "200-240 MW", "stated")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/k{day}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus draws {raw} from the grid.",
                             text=f"The campus draws {raw} from the grid.", published_at=day)
        add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw=raw,
                  from_event=ev.id, kind=kind)
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "100 <span class='chip'>forecast</span>" not in (dest / "index.html").read_text()


def test_a_batch_a_person_started_is_not_counted_as_a_persons_review(store, schema, uk,
                                                                      tmp_path):
    from analects.core.site import build_site
    from analects.core.writes import merge
    imported(store, schema)
    from analects.core.sources import add_event
    from analects.core.writes import add_claim
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    ev, _, _ = add_event(store, schema.source_types, url="https://teesside.example/h",
                         source_type="press_release", locator="p.4",
                         quote="The campus will be 30 m tall.",
                         text="The campus will be 30 m tall.", published_at="2026-09-04")
    add_claim(store, schema, entity_id=site.id, prop="height_m", raw="30 m", from_event=ev.id)
    merge(store, all_=True, schema=schema, actor="user")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "accepted by a person" not in (dest / "methods.html").read_text()


def test_the_forecast_on_the_front_page_is_quoted_on_its_sites_page(store, schema, uk,
                                                                      tmp_path):
    """A reader who follows a front-page figure to its site finds it quoted there,
    however each source is dated (D66g)."""
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    for day, mw in (("2026-H1", "100 MW"), ("2026-Q3", "200 MW"), ("2026-11-01", "300 MW")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{day}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw up to {mw} from the grid.",
                             text=f"The campus will draw up to {mw} from the grid.",
                             published_at=day)
        add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw", raw=mw,
                  from_event=ev.id, kind="projection")
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    assert "300 <span class='chip'>forecast</span>" in (dest / "index.html").read_text()
    assert "up to 300 MW" in (dest / "site" / f"{site.id}.html").read_text()


def test_how_it_was_made_claims_no_safeguard_a_batch_may_not_have_had():
    """A batch under `write_policy: auto` ran no checks: the page must not say it did."""
    from analects.core.site import made_page
    page = made_page({"policy": 3}, None)
    assert "3" in page and "holds back" not in page


def test_a_kept_local_figure_is_not_shown_beside_a_public_range_it_agrees_with(
        store, schema, uk, tmp_path):
    """A value kept local never reaches a page, even as the figure a public range is
    shown as because the two agree (D66)."""
    from analects.core.bundles import keep_local
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    made = {}
    for day, raw, where in (("2026-06-01", "220 MW", "private"),
                            ("2026-07-01", "200-240 MW", "public")):
        ev, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{where}",
                             source_type="press_release", locator="p.1",
                             quote=f"The campus will draw {raw} from the grid.",
                             text=f"The campus will draw {raw} from the grid.",
                             published_at=day)
        made[where] = add_claim(store, schema, entity_id=site.id, prop="grid_capacity_mw",
                                raw=raw, from_event=ev.id, kind="projection").id
    merge(store, all_=True, schema=schema, policy="auto")
    keep_local(store, [made["private"]], why="an invented private figure")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    written = "".join(f.read_text() for f in dest.rglob("*") if f.is_file())
    assert "220" not in written
    assert "200-240 MW" in (dest / "site" / f"{site.id}.html").read_text()


def test_a_relation_partly_kept_local_shows_its_target_by_its_name_now(store, schema, uk,
                                                                        tmp_path):
    """Only a figure is shown as its own claim wrote it: an organisation is named as
    it is called now (D12c, D66h)."""
    from analects.core.bundles import keep_local
    from analects.core.relations import add_relation
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, add_entity, merge
    imported(store, schema)
    [site] = store.query("SELECT e.id FROM entities e JOIN claims c ON c.entity_id = e.id "
                         "AND c.property = 'name' WHERE e.type = 'data_center' AND "
                         "json_extract(c.value, '$.value') LIKE 'Wilton%'")
    ev, _, _ = add_event(store, schema.source_types, url="https://teesside.example/old",
                         source_type="press_release", locator="p.1",
                         quote="Invented Builders Ltd will develop Wilton.",
                         text="Invented Builders Ltd will develop Wilton.",
                         published_at="2026-05-01")
    org = add_entity(store, schema, type_name="organisation", from_event=ev.id,
                     fields={"name": "Invented Builders Ltd", "type": "company"},
                     rejected_candidates="none").id
    rel = {}
    for where in ("public", "private"):
        e2, _, _ = add_event(store, schema.source_types, url=f"https://teesside.example/{where}",
                             source_type="press_release", locator="p.1",
                             quote="Invented Builders Ltd will develop Wilton.",
                             text="Invented Builders Ltd will develop Wilton.",
                             published_at="2026-06-01")
        rel[where] = add_relation(store, schema, subject=site.id, edge="developer",
                                  object_=org, from_event=e2.id).id
    merge(store, all_=True, schema=schema, policy="auto")
    keep_local(store, [rel["private"]], why="an invented private source")
    ev3, _, _ = add_event(store, schema.source_types, url="https://register.example/renamed",
                          source_type="official_record", locator="name",
                          quote="Renamed Builders Ltd", text="Renamed Builders Ltd",
                          published_at="2026-09-01")
    add_claim(store, schema, entity_id=org, prop="name", raw="Invented Builders Ltd",
              from_event=ev3.id, retract=True)
    add_claim(store, schema, entity_id=org, prop="name", raw="Renamed Builders Ltd",
              from_event=ev3.id)
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    page = (dest / "site" / f"{site.id}.html").read_text()
    assert "Builders Ltd" in page, "the developer is shown"
    assert "Renamed Builders Ltd" in page

def test_a_site_no_application_places_is_pinned_by_its_own_status(store, schema, uk,
                                                                   tmp_path):
    """On a planning map, a site whose applications say nothing of where it has got
    to is coloured by its own status, not left as "Other" (D66i)."""
    import json
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    imported(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://operator.example/hall",
                         source_type="press_release", locator="p.1",
                         quote="Invented Hall is live and serving customers.",
                         text="Invented Hall is live and serving customers.",
                         published_at="2026-09-01")
    add_entity(store, schema, type_name="data_center", from_event=ev.id,
               fields={"name": "Invented Hall data centre", "country": "GB",
                       "region": "England", "status": "operational",
                       "coordinates": "52.1,-1.1"}, rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    dest = tmp_path / "england"
    build_site(store, schema, dest, scope="england-data-centres")
    pins = {f["properties"]["name"]: f["properties"]["stage"]
            for f in json.loads((dest / "sites.geojson").read_text())["features"]}
    assert pins["Invented Hall data centre"] == "Operating"


def test_a_place_no_pack_describes_is_spoken_of_plainly():
    """analects names no place itself: a scope whose packs describe none gets the plain
    words, and is never sectioned (D66f)."""
    from analects.core.site import nation_of, said_for
    assert nation_of(["country=GB", "region=England"], {}) is None
    kinds, _, words = said_for(None, {})
    assert words["appeals"] == "the national appeals bodies" and kinds["appeal"] == "Appeal"
    places = {"England": {"appeals": "the Planning Inspectorate", "direction": "A direction"}}
    assert nation_of(["country=GB", "region=England"], places) == "England"
    assert nation_of(["country=GB"], places) is None


def test_a_sweep_naming_a_rule_the_scope_lacks_writes_nothing(store, schema, uk):
    from analects.core.scopes import sweep_record
    from analects.core.writes import WriteError
    before = store.query("SELECT count(*) AS n FROM sweeps")[0].n
    with pytest.raises(WriteError, match="does not declare"):
        sweep_record(store, schema, "england-data-centres", {
            "checked": [{"channel": "planit-search"}],
            "candidates": [{"name": "Invented/1", "channel": "planit-search",
                            "excluded": {"rule": "not a rule here", "why": "x"}}]})
    assert store.query("SELECT count(*) AS n FROM sweeps")[0].n == before


def test_a_value_kept_local_reaches_no_page_download_or_map(store, schema, uk, tmp_path):
    """D66: a claim a person kept local is left out of everything a site writes,
    while the rest of its entity is shown."""
    from analects.core.bundles import keep_local
    from analects.core.site import build_site
    imported(store, schema)
    [claim] = store.query(
        "SELECT c.id FROM claims c JOIN claims n ON n.entity_id = c.entity_id "
        "AND n.property = 'permit_number' WHERE c.property = 'objections' "
        "AND json_extract(n.value, '$.value') = '25/00573/OUT' AND c.status = 'merged'")
    keep_local(store, [claim.id], why="an invented reason to keep it here")
    dest = tmp_path / "site"
    build_site(store, schema, dest, scope="england-data-centres")
    written = {p.relative_to(dest).as_posix(): p.read_text() for p in dest.rglob("*")
               if p.is_file()}
    assert any("25/00573/OUT" in t for t in written.values())     # the application is shown
    for name, text in written.items():
        assert "967" not in text, name


def test_a_scope_worked_only_through_local_channels_is_not_published(store, schema, uk,
                                                                     tmp_path):
    from analects.core.scopes import channel_add, scope_add
    from analects.core.site import SiteError, build_site
    scope_add(store, schema, "private-sites", type_name="data_center",
              where=["country=GB", "region=England"], criteria="invented")
    channel_add(store, "private-sites", "a-private-list", kind="list", how="a list kept here",
                local_only=True)
    with pytest.raises(SiteError, match="local-only channels"):
        build_site(store, schema, tmp_path / "s", scope="private-sites")


def test_a_scope_no_planning_record_follows_is_told_by_its_own_readings(store, schema,
                                                                       tmp_path):
    """D66: an invented US site — no application, councillor or company register —
    gets a page of who is behind it and every reading of its status and power,
    and links to no page its scope does not hold."""
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, add_entity, merge
    text = ("Invented Mesa campus, Invented County, Texas. Developer: Invented Builders "
            "LLC. Construction began in March 2025. The campus runs at 200 MW. "
            "Operational since January 2026, now 300 MW.")
    ev, _, _ = add_event(store, schema.source_types, url="https://mesa.example/news",
                         source_type="management_statement", locator="p1",
                         quote="Invented Mesa campus, Invented County, Texas", text=text,
                         published_at="2026-02-01")
    builder = add_entity(store, schema, type_name="organisation", from_event=ev.id,
                         fields={"name": "Invented Builders LLC"},
                         rejected_candidates="none").id
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Mesa campus", "country": "US",
                              "region": "TX", "county": "Invented County",
                              "status": "construction"},
                      edges={"developer": builder}, rejected_candidates="none").id
    for prop, value, since, quote in (
            ("it_power_mw", 200, "2025-06-01", "The campus runs at 200 MW."),
            ("status", "operational", "2026-01-01", "Operational since January 2026"),
            ("it_power_mw", 300, "2026-01-01", "now 300 MW")):
        e2, _, _ = add_event(store, schema.source_types, url="https://mesa.example/news",
                             source_type="management_statement", locator="p1",
                             quote=quote, text=text, published_at="2026-02-01")
        add_claim(store, schema, entity_id=site, prop=prop, raw=str(value), from_event=e2.id,
                  valid_from=since)
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "us-data-centres", type_name="data_center",
              where=["country=US"], criteria="invented")
    dest = tmp_path / "site"
    got = build_site(store, schema, dest, scope="us-data-centres")
    assert got["sites"] == 1 and got["applications"] == 0
    names = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    assert {"applications.csv", "representatives.html", "companies.html"}.isdisjoint(names)
    index = (dest / "index.html").read_text()
    assert "<h1>US data centres</h1>" in index
    assert "representatives.html" not in index and "applications.csv" not in index
    assert "Invented County, TX" in index
    page = (dest / "site" / f"{site}.html").read_text()
    assert "Who is behind it" in page and "Invented Builders LLC" in page
    # every reading, each dated and quoted, not only the latest
    assert "200" in page and "300" in page and "1 Jan 2026" in page
    assert "Counts of representations" not in page
    rows = (dest / "sites.csv").read_text().splitlines()
    assert rows[0].startswith("name,status,") and "Invented Mesa campus" in rows[1]


def test_an_atrium_register_naming_its_application_only_in_its_title_is_read():
    """D66b: Vale of Glamorgan's skin — a table of `label` cells, and the
    reference only in the page title. Invented, in its shape."""
    from analects.core.importers.planning.portals import atrium_rows
    url = "https://register.example/Planning/Display/2026/00001/FUL"
    cell = "<tr> <td><label for='x'>{}</label></td> <td>{}</td> </tr>"
    page = ("<html><head><title>Planning application: 2026/00001/FUL - Invented Council"
            "</title></head><body><table>" + "".join(cell.format(k, v) for k, v in (
                ("Application Number", "2026/00001/FUL"), ("Location", "Land at Invented Farm"),
                ("Proposal", "Erection of a Class B8 data centre"), ("Decision", "Approved"),
                ("Applicant", "Invented Data Ltd"), ("Applicant&#39;s Address", "Decoy Street"),
                ("Date Valid", "13/03/2026"))) + "</table></body></html>")
    portal = portal_for(url)
    rows = dict(atrium_rows(page, url, portal))
    assert portal.reference(rows, url) == "2026/00001/FUL"
    assert rows["Proposal"] == "Erection of a Class B8 data centre"
    assert rows["Decision"] == "Approved" and rows["Applicant"] == "Invented Data Ltd"
    assert "decoy" not in json.dumps(rows).casefold()


def test_a_kind_written_straight_after_the_number_is_read():
    """D66b: Ealing's "253874FUL"."""
    assert permit_type("253874FUL") == "planning_permission"
    assert permit_type("253875OUT") == "outline"
    assert permit_type("2538FULLER") == "other"


def test_a_register_whose_title_repeats_itself_names_its_council_last():
    """D66b: "Planning register | Planning register | West Northamptonshire Council"."""
    from analects.core.importers.planning.portals import atrium_publisher
    assert atrium_publisher("<title>Planning register | Planning register | Invented District "
                            "Council</title>") == "Invented District Council"
    assert atrium_publisher("<title>Planning application | Invented Borough Council"
                            "</title>") == "Invented Borough Council"
