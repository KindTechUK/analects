"""Slice 32: Scottish planning from the councils' portals and the DPEA (D57).

The captures under tests/golden/sources/scotland/ are real public records,
reduced to the rows the importer reads, with invented decoys where a real page
carries people (an agent, a case officer, a reporter, residents who objected),
so a test can prove those are never read.
"""

from __future__ import annotations

import zlib
from pathlib import Path

import pytest

from analects.core import fetch as fetching
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.scottish_planning import (application_url, counts, iso_date,
                                                 permit_type, planit_url, table_rows)
from analects.core.views import query_run

SOURCES = Path(__file__).resolve().parents[1] / "golden" / "sources" / "scotland"
FALKIRK = "https://edevelopment.falkirk.gov.uk/online/applicationDetails.do?keyVal=TFY4B9HC05J00"
EDINBURGH = ("https://citydev-portal.edinburgh.gov.uk/idoxpa-web/applicationDetails.do"
             "?keyVal=T16TBMEWJO800")
DPEA = "https://www.dpea.scotland.gov.uk/CaseDetails.aspx?ID=128582"


def pages() -> dict[str, str]:
    """Every page the two chains read. Edinburgh's documents tab is not here, as
    it was not readable when these were captured: that page is noted, not
    guessed at."""
    out = {DPEA: (SOURCES / "dpea-128582.html").read_text()}
    for name, base, ref in (("falkirk-larbert", FALKIRK, "P/26/0237/FUL"),
                            ("edinburgh-gyle", EDINBURGH, "25/04239/PPP")):
        for tab, suffix in (("summary", "summary"), ("dates", "dates"),
                            ("neighbourComments", "comments"), ("details", "details")):
            out[application_url(base, tab)] = (SOURCES / f"{name}-{suffix}.html").read_text()
        out[planit_url(base, ref)] = (SOURCES / f"{name}-planit.json").read_text()
    out[application_url(FALKIRK, "documents")] = \
        (SOURCES / "falkirk-larbert-documents.html").read_text()
    return out


def held_sites(store, schema):
    """The two sites, as research would have left them: each from a source that
    places it. The importer attaches applications to sites; it never makes one."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    for name, locality, url, quote in (
            ("Larbert data centre", "Larbert", FALKIRK,
             "Land To The North East Of Glenbervie Nursery Stirling Road Larbert"),
            ("South Gyle data centre", "Edinburgh", EDINBURGH, "1 Redheughs Avenue, Edinburgh")):
        ev, _, _ = add_event(store, schema.source_types, url=url + "&activeTab=map",
                             source_type="official_record", locator="Address", quote=quote,
                             text=f"Address: {quote}", published_at="2026-06-01")
        add_entity(store, schema, type_name="data_center", from_event=ev.id,
                   fields={"name": name, "country": "GB", "region": "Scotland",
                           "locality": locality}, rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")


def replay(held: dict[str, str]):
    def read(url, t, m):
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    return read


@pytest.fixture
def portals(monkeypatch, tmp_path, store, schema):
    held_sites(store, schema)
    monkeypatch.setattr(fetching, "READER", replay(pages()))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    return SOURCES / "applications.yaml"


def imported(store, schema, path):
    return run_import(store, schema, "scottish-planning", str(path))


def rows(result: dict) -> list[dict]:
    return [dict(zip(result["columns"], r)) for r in result["rows"]]


def permits(store, schema):
    from analects.core.views import run_sql
    return {r["reference"]: r for r in rows(run_sql(
        store, schema, "SELECT permit_number AS reference, * FROM v_permit", limit=None))}


# ------------------------------------------------------------------ parsing


def test_the_portal_tables_and_dates_read_as_written():
    rows = dict(table_rows((SOURCES / "falkirk-larbert-summary.html").read_text()))
    assert rows["Reference"] == "P/26/0237/FUL"
    assert rows["Status"] == "Awaiting decision"
    assert iso_date("Thu 25 Jun 2026") == "2026-06-25" and iso_date("Not Available") is None
    assert [permit_type(r) for r in ("25/00552/PAN", "25/03079/SCR", "26/01243/PPP",
                                     "P/26/0237/FUL", "25/00744/EIASCR")] == \
        ["pan", "eia_screening", "ppp", "planning_permission", "eia_screening"]


def test_the_comments_tab_is_only_its_counts():
    page = (SOURCES / "falkirk-larbert-comments.html").read_text()
    assert "Invented Resident" in page                       # the decoy is on the page
    assert dict(counts(page)) == {"Total Consulted": "154", "Comments Received": "7215",
                                  "Objections": "7105", "Supporting": "83"}


# ------------------------------------------------------------------ importing


def test_an_application_chain_lands_with_its_deadlines_and_counts(store, schema, portals):
    result = imported(store, schema, portals)
    skipped = [o for o in result.records if o.outcome == "skipped"]
    assert [o.subject for o in skipped] == [application_url(EDINBURGH, "documents")]
    assert "404" in skipped[0].detail                  # noted, and the rest still lands
    p = permits(store, schema)
    larbert = p["P/26/0237/FUL"]
    assert larbert["authority"] == "Falkirk Council" and larbert["status"] == "under_review"
    assert larbert["neighbour_consultation_expires"] == "2026-06-25"
    assert larbert["determination_deadline"] == "2026-10-04"
    assert larbert["objections"] == 7105 and larbert["applicant"] == "Apatura DC Project 5 Ltd"
    assert larbert["for"] == "Larbert data centre"
    gyle = p["25/04239/PPP"]
    assert gyle["status"] == "denied" and gyle["comments_until"] == "2025-10-01"
    appeal = p["PPA-230-2794"]
    assert appeal["permit_type"] == "appeal" and appeal["authority"] == "Scottish Government - DPEA"
    assert appeal["follows"], "the appeal follows the refused application"


def test_no_one_who_wrote_in_or_works_the_case_is_stored(store, schema, portals):
    imported(store, schema, portals)
    stored = [zlib.decompress(r[0]).decode() for r in store.db.execute("SELECT body FROM captures")]
    stored += [r[0] or "" for r in store.db.execute("SELECT quote FROM events")]
    stored += [r[0] or "" for r in store.db.execute("SELECT value FROM claims")]
    blob = "\n".join(stored)
    for decoy in ("Invented Resident", "A. N. Example", "B. Sample", "Invented Reporter",
                  "Example Street", "Invented Agent", "Invented Person", "Invented Planning",
                  "Invented Neighbour", "invented resident", "INVENTED CORRESPONDENT"):
        assert decoy not in blob, decoy
    assert "Objections: 7105" in blob


def test_importing_again_changes_nothing(store, schema, portals):
    imported(store, schema, portals)
    again = imported(store, schema, portals)
    assert {o.outcome for o in again.records if o.outcome != "skipped"} == {"unchanged"}
    assert [o.subject for o in again.records if o.outcome == "skipped"] == \
        [application_url(EDINBURGH, "documents")]          # still not there


def test_a_deadline_that_moves_is_dated_by_the_reading(store, schema, portals, monkeypatch):
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T12:00:00+00:00")
    imported(store, schema, portals)
    held = pages()
    key = application_url(FALKIRK, "dates")
    held[key] = held[key].replace("Sun 12 Jul 2026", "Sun 19 Jul 2026")   # extended
    assert "19 Jul" in held[key]
    monkeypatch.setattr(fetching, "READER", replay(held))
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-05T12:00:00+00:00")
    imported(store, schema, portals)
    assert permits(store, schema)["P/26/0237/FUL"]["advert_expires"] == "2026-07-19"


def test_a_site_given_as_anything_but_a_held_name_is_refused(store, schema, portals, tmp_path):
    f = tmp_path / "apps.yaml"
    f.write_text(f"- site: {{name: Larbert}}\n  applications: ['{FALKIRK}&activeTab=summary']\n")
    with pytest.raises(ImportFailed, match="research"):
        imported(store, schema, f)


def test_the_council_is_the_one_the_page_names(store, schema, portals):
    imported(store, schema, portals)
    p = permits(store, schema)
    assert p["25/04239/PPP"]["authority"] == "The City of Edinburgh Council"


def test_a_site_named_but_not_held_waits(store, schema, portals, tmp_path):
    f = tmp_path / "apps.yaml"
    f.write_text(f"- site: Nowhere Campus\n  applications: ['{FALKIRK}&activeTab=summary']\n")
    result = imported(store, schema, f)
    assert any(o.outcome == "deferred" and "Nowhere Campus" in (o.detail or "")
               for o in result.records)


def test_reading_the_portals_needs_fetch_record(store, schema, tmp_path):
    (tmp_path / "analects.yaml").write_text("fetch: off\n")
    with pytest.raises(ImportFailed, match="fetch: record"):
        imported(store, schema, SOURCES / "applications.yaml")


def test_open_for_comment_lists_what_can_still_be_objected_to(store, schema, portals,
                                                              monkeypatch):
    imported(store, schema, portals)
    # date('now') is the database's clock: an application whose advert closes on
    # 12 July is open on 1 July and gone by August
    open_ = rows(query_run(store, schema, "open_for_comment", limit=None))
    assert all(r["comments_until"] >= "2026" for r in open_)
    due = rows(query_run(store, schema, "decisions_due", limit=None))
    assert {r["reference"] for r in due} >= {"P/26/0237/FUL", "PPA-230-2794"}


def test_an_application_with_no_status_is_open_while_its_deadline_lasts(store, schema,
                                                                        monkeypatch):
    """A status no portal word maps is unknown, not decided: the application is
    still open for comment until its consultation closes (D57b)."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    monkeypatch.setenv("ANALECTS_NOW", "2026-11-03T12:00:00+00:00")
    quote = "Neighbour Consultation Expiry Date: Thu 19 Nov 2026"
    ev, _, _ = add_event(store, schema.source_types, source_type="official_record",
                         url="https://planning.example.gov.uk/applicationDetails.do?keyVal=X1",
                         locator="Dates", quote=quote, text=quote, published_at="2026-11-01")
    add_entity(store, schema, type_name="permit", from_event=ev.id,
               fields={"title": "Invented proposal", "permit_number": "26/0001/PIP",
                       "permit_type": "ppp", "neighbour_consultation_expires": "2026-11-19"},
               rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    open_ = rows(query_run(store, schema, "open_for_comment", limit=None))
    assert [(r["reference"], r["status"]) for r in open_] == [("26/0001/PIP", None)]


# ------------------------------------------------------------------ the site


def scotland(store, schema):
    from analects.core.scopes import scope_add
    scope_add(store, schema, "scotland-data-centres", type_name="data_center",
              where=["country=GB", "region=Scotland"],
              criteria="Proposed and operating data centres in Scotland")
    return "scotland-data-centres"


def test_the_public_site_shows_deadlines_and_quotes_and_nothing_else(store, schema, portals,
                                                                     tmp_path, monkeypatch):
    from datetime import date

    from analects.core.site import build_site
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T12:00:00+00:00")
    imported(store, schema, portals)
    scope = scotland(store, schema)
    out = build_site(store, schema, tmp_path / "site", scope=scope, on=date(2026, 7, 1))
    assert out["sites"] == 2 and out["applications"] == 3 and out["open_for_comment"] == 1
    index = (tmp_path / "site" / "index.html").read_text()
    assert "P/26/0237/FUL" in index and "11 days left" in index        # 12 July, from 1 July
    assert "CC-BY-4.0" in index
    pages = "\n".join(f.read_text() for f in (tmp_path / "site").rglob("*.html"))
    assert "“Objections: 7105”" in pages                              # the line, not the table
    for decoy in ("Invented Resident", "A. N. Example", "Invented Reporter"):
        assert decoy not in pages


def test_the_site_publishes_only_its_scope_and_nothing_kept_local(store, schema, portals,
                                                                   tmp_path):
    from analects.core.bundles import keep_local
    from analects.core.site import build_site
    from analects.core.writes import resolve_ref
    imported(store, schema, portals)
    scope = scotland(store, schema)
    gyle = resolve_ref(store, schema, "South Gyle data centre")
    keep_local(store, [gyle], "not ready to publish")
    build_site(store, schema, tmp_path / "site", scope=scope)
    pages = "\n".join(f.read_text() for f in (tmp_path / "site").rglob("*.html"))
    assert "Larbert data centre" in pages and "South Gyle" not in pages


def test_a_private_term_refuses_the_site(store, schema, portals, tmp_path):
    from analects.core.site import SiteError, build_site
    imported(store, schema, portals)
    scope = scotland(store, schema)
    (tmp_path / "analects.yaml").write_text("fetch: record\nprivate_terms: [Glenbervie]\n")
    with pytest.raises(SiteError, match="Glenbervie"):
        build_site(store, schema, tmp_path / "site", scope=scope)
    assert not (tmp_path / "site" / "index.html").exists()


def test_the_prompt_puts_what_is_open_for_comment_first(store, schema, portals, monkeypatch):
    from datetime import date

    from analects.core.research import render_research_prompt, research_prompt
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T12:00:00+00:00")
    imported(store, schema, portals)
    scope = scotland(store, schema)
    text = render_research_prompt(research_prompt(store, schema, scope, on=date(2026, 7, 1)))
    find = text.split("WHAT TO FIND")[1]
    assert "Open for representations now" in find
    assert "Larbert data centre: P/26/0237/FUL (Falkirk Council), comments until 2026-07-12" in find


def test_a_screening_is_answered_not_granted_and_a_pan_is_notified():
    from analects.core.importers.scottish_planning import eia_outcome, status_of
    assert status_of({"Decision": "EIA Not Required", "Status": "Decided"},
                     "eia_screening") == "determined"
    assert eia_outcome("EIA Not Required") == "no"
    assert eia_outcome("Screening opinion - EIA required") == "yes"
    assert eia_outcome("17 Aug 2026 (EIA Required)") == "yes"
    assert eia_outcome("Environmental Assessment Not Required") == "no"
    assert status_of({"Decision": "Pre-application Consultation approved."}, "pan") == "notified"
    assert status_of({"Decision": "Refused"}, "ppp") == "denied"


def test_a_recalled_appeal_reads_as_recalled(store, schema, portals):
    imported(store, schema, portals)
    assert permits(store, schema)["PPA-230-2794"]["status"] == "recalled"


def test_who_decides_is_read_from_the_portal_and_from_a_recall(store, schema, portals):
    """Slice 37 (D62): the details tab's decision level, and a DPEA recall."""
    from analects.core.importers import Dataset
    from analects.core.importers.scottish_planning import _details, decision_level
    assert decision_level("Delegated Decision") == "delegated"
    assert decision_level("Committee") == "committee"
    assert decision_level("Local Review Body (Committee)") == "local_review_body"
    assert decision_level("Full Council") == "full_council"
    assert decision_level("Not Applicable") is None
    data = Dataset(text="Expected Decision Level: Committee", url="https://portal.example/d",
                   source_type="official_record")
    data.rows = [("Expected Decision Level", "Committee")]
    [record] = _details(data, {"reference": "26/0001/PPP", "observed": "2026-09-29"})
    assert record.quote == "Expected Decision Level: Committee"
    assert record.ops[0]["value"] == "committee" and record.ops[0]["valid_from"] == "2026-09-29"
    imported(store, schema, portals)
    assert permits(store, schema)["PPA-230-2794"]["decision_level"] == "ministers"


def test_an_applicant_that_names_a_person_is_not_read():
    from analects.core.importers.scottish_planning import organisation_only
    assert organisation_only("Apatura DC Project 5 Ltd")
    assert not organisation_only("Mr A Example Widgets Limited")     # invented
    assert not organisation_only("Dr B Sample Holdings Ltd")         # invented
    assert not organisation_only("C Example")                        # no organisation word


def test_the_site_refuses_a_page_that_names_a_person(store, schema, portals, tmp_path):
    from analects.core.site import SiteError, build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge, resolve_ref
    imported(store, schema, portals)
    scope = scotland(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://press.example/x",
                         source_type="reporting", locator="p1",
                         quote="said Mr Invented Person of the firm",
                         text="The site, said Mr Invented Person of the firm, is large.")
    add_claim(store, schema, entity_id=resolve_ref(store, schema, "Larbert data centre"),
              prop="address", raw="said Mr Invented Person of the firm", from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")
    with pytest.raises(SiteError, match="names a person"):
        build_site(store, schema, tmp_path / "site", scope=scope)


# ------------------------------------------------------------------ slice 33 (D58)


def coordinates(store, schema, name):
    from analects.core.writes import resolve_ref
    rows = store.query("SELECT kind, method, json_extract(value,'$.value') AS v FROM claims "
                       "WHERE entity_id=? AND property='coordinates' AND status='merged'",
                       (resolve_ref(store, schema, name),))
    return [(r.kind, r.method, r.v) for r in rows]


def test_each_application_is_placed_by_planit_and_the_site_by_its_first(store, schema,
                                                                       portals):
    result = imported(store, schema, portals)
    p = permits(store, schema)
    assert p["P/26/0237/FUL"]["coordinates"] == "56.03204,-3.843846"
    assert p["25/04239/PPP"]["coordinates"] == "55.932402,-3.308468"
    # the site is where its application is, derived, naming how
    assert coordinates(store, schema, "Larbert data centre") == \
        [("derived", "from_application", "56.03204,-3.843846")]
    assert len(result.derived) == 2
    ev = store.query("SELECT e.quote, s.source_type, s.publisher FROM claims c "
                     "JOIN events e ON e.id=c.event_id JOIN sources s ON s.id=e.source_id "
                     "WHERE c.property='coordinates' AND c.kind='stated' LIMIT 1")[0]
    assert ev.source_type == "aggregator" and ev.publisher == "PlanIt"
    assert ev.quote.startswith("location_y: ")


def test_a_placed_site_is_not_moved_by_a_later_reading(store, schema, portals, monkeypatch):
    imported(store, schema, portals)
    held = pages()
    key = planit_url(application_url(FALKIRK, "summary"), "P/26/0237/FUL")
    held[key] = held[key].replace("56.03204", "56.05")
    monkeypatch.setattr(fetching, "READER", replay(held))
    monkeypatch.setenv("ANALECTS_NOW", "2030-01-01T00:00:00+00:00")        # long after
    imported(store, schema, portals)
    assert coordinates(store, schema, "Larbert data centre") == \
        [("derived", "from_application", "56.03204,-3.843846")]


def test_the_documents_worth_reading_become_leads_and_nothing_else(store, schema, portals):
    imported(store, schema, portals)
    leads = store.query("SELECT text, source_url, reason FROM deferred ORDER BY text")
    texts = "\n".join(r.text for r in leads)
    assert {r.reason for r in leads} == {"unread_source"}
    assert "Planning statement" in texts and "technical review" in texts
    assert "Consultation response- scottish environmental protection agency" in texts
    assert "Noise impact" not in texts and "Drawing" not in texts
    assert "Invented" not in texts and "invented" not in texts
    assert "INVENTED CORRESPONDENT" not in texts          # an email names its sender
    assert "activeTab=documents" in texts        # where to open it from (D58)
    statement = next(r for r in leads if "Planning statement" in r.text)
    assert statement.source_url.endswith("Planning_Statement-1644123.pdf")
    assert "megawatts" in statement.text and "open it from https:" in statement.text


def test_a_document_already_led_to_is_not_led_to_again(store, schema, portals, monkeypatch):
    from analects.core.notes import close
    imported(store, schema, portals)
    n = store.query("SELECT COUNT(*) AS n FROM deferred")[0].n
    lead = store.query("SELECT id FROM deferred WHERE text LIKE '%Planning statement%'")[0]
    close(store, target_id=lead.id, kind="dropped", why="read and recorded")
    monkeypatch.setenv("ANALECTS_NOW", "2030-01-01T00:00:00+00:00")
    imported(store, schema, portals)
    assert store.query("SELECT COUNT(*) AS n FROM deferred")[0].n == n


# ------------------------------------------------------------------ manners (D58)


def counting(monkeypatch):
    held, asked = pages(), []

    def read(url, t, m):
        asked.append(url)
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    monkeypatch.setattr(fetching, "READER", read)
    return asked


def test_a_page_read_recently_is_not_read_again(store, schema, portals, monkeypatch):
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T09:00:00+00:00")
    asked = counting(monkeypatch)
    imported(store, schema, portals)
    first = len(asked)
    assert first == 13                  # 6 pages an application, and the DPEA case
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T15:00:00+00:00")     # six hours on
    again = imported(store, schema, portals)
    # only the page that could not be read is asked for again
    assert asked[first:] == [application_url(EDINBURGH, "documents")]
    assert again.reused == 12 and {o.outcome for o in again.records} <= {"unchanged",
                                                                        "skipped"}


def test_refresh_reads_them_all_again(store, schema, portals, monkeypatch):
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T09:00:00+00:00")
    asked = counting(monkeypatch)
    imported(store, schema, portals)
    run_import(store, schema, "scottish-planning", str(portals), refresh=True)
    assert len(asked) == 26


def test_a_council_that_refuses_is_left_alone(store, schema, portals, monkeypatch):
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T09:00:00+00:00")
    asked = []

    def refusing(url, t, m):
        asked.append(url)
        if "falkirk" in url:
            raise fetching.FetchError(f"could not fetch {url}: EOF occurred in violation "
                                      "of protocol")
        return pages().get(url) or (_ for _ in ()).throw(
            fetching.FetchError(f"{url} returned 404"))
    monkeypatch.setattr(fetching, "READER", refusing)
    result = imported(store, schema, portals)
    assert sum("falkirk" in u for u in asked) == 1          # asked once, then left
    assert any("EOF" in (o.detail or "") for o in result.records)
    assert permits(store, schema)["25/04239/PPP"]            # the others still read
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T12:00:00+00:00")
    again = imported(store, schema, portals)
    assert sum("falkirk" in u for u in asked) == 1          # and not the next run either
    assert any("asked again 20 hours after" in (o.detail or "") for o in again.records)
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-02T09:00:00+00:00")
    imported(store, schema, portals)
    assert sum("falkirk" in u for u in asked) == 2          # a day on, once more


def test_a_council_is_asked_for_so_many_pages_a_day(store, schema, portals, monkeypatch,
                                                    tmp_path):
    (tmp_path / "analects.yaml").write_text("fetch: {mode: record, daily_pages: 3}\n")
    asked = counting(monkeypatch)
    result = imported(store, schema, portals)
    assert sum("falkirk" in u for u in asked) == 3
    assert any("come back tomorrow" in (o.detail or "") for o in result.records)


# ------------------------------------------------------------------ what the developer says (D58)

#: An invented planning statement: the shape of a real one, none of its words.
STATEMENT_URL = ("https://edevelopment.falkirk.gov.uk/online/files/0347A2A95EB37E5CB986E4312FF09B26"
                 "/pdf/P_26_0237_FUL-Planning_Statement-1644123.pdf")
STATEMENT = ("GRID REFERENCE: X 285000, Y 683700\n"
             "4.1 The campus will have a Gross Internal Area of approximately 120,000 square "
             "meters and buildings 24 metres high.\n"
             "4.2 Underground diesel storage will hold a 48-hour supply for backup generators.\n"
             "6.3 Once operational it will support around 1,300 permanent jobs.\n")


def mention(prop, value, quote, **kw):
    return {"entity_text": "Larbert data centre", "type": "data_center", "property": prop,
            "value": value, "quote": quote, "locator": "planning statement", **kw}


def statement_recorded(store, schema, scope):
    from analects.core.config import load_config
    from analects.core.scopes import sweep_record
    from analects.core.writes import merge
    out = sweep_record(store, schema, scope, {"documents": [{
        "url": STATEMENT_URL, "source_type": "management_statement",
        "published_at": "2026-05-29", "text": STATEMENT,
        "mentions": [
            mention("floorspace_m2", "~120000", "Gross Internal Area of approximately "
                    "120,000 square meters"),
            mention("height_m", "24 m", "buildings 24 metres high"),
            mention("backup_fuel", "diesel, a 48-hour supply",
                    "Underground diesel storage will hold a 48-hour supply"),
            mention("jobs_operational", "~1300", "around 1,300 permanent jobs",
                    kind="projection"),
            mention("grid_reference", "X 285000, Y 683700", "X 285000, Y 683700")]}]},
        cfg=load_config())
    merge(store, all_=True, schema=schema, policy="auto")
    return out


def test_what_the_developer_says_leads_the_site_page_and_what_it_leaves_out_says_so(
        store, schema, portals, tmp_path):
    from analects.core.site import build_site
    from analects.core.writes import resolve_ref
    scope = scotland(store, schema)
    statement_recorded(store, schema, scope)
    imported(store, schema, portals)
    build_site(store, schema, tmp_path / "site", scope=scope)
    larbert = resolve_ref(store, schema, "Larbert data centre")
    page = (tmp_path / "site" / "site" / f"{larbert}.html").read_text()
    says = page.split("What the developer says")[1].split("<h2>")[0]
    assert "~120,000 m²" in says and "24 m" in says and "diesel, a 48-hour supply" in says
    assert "1,300" in says and "forecast" in says               # a projection says so
    assert "Backup generators</td><td class='unstated'>not stated in the documents read" in says
    assert "management" not in says and "falkirk.gov.uk" in says   # linked, not copied
    gyle = resolve_ref(store, schema, "South Gyle data centre")
    other = (tmp_path / "site" / "site" / f"{gyle}.html").read_text()
    assert "not yet read" in other                             # nothing of theirs read yet


def test_a_quoted_grid_reference_places_a_site_before_any_application(store, schema, portals):
    scope = scotland(store, schema)
    out = statement_recorded(store, schema, scope)
    assert [l["method"] for l in out["located"]] == ["osgb36_to_wgs84"]
    (kind, method, value), = coordinates(store, schema, "Larbert data centre")
    assert (kind, method) == ("derived", "osgb36_to_wgs84")
    lat, lon = map(float, value.split(","))
    assert abs(lat - 56.0324) < 0.002 and abs(lon + 3.8472) < 0.004
    imported(store, schema, portals)                            # the application's point
    assert len(coordinates(store, schema, "Larbert data centre")) == 1   # does not move it


def test_the_map_and_the_downloads_hold_the_scope_and_say_what_is_not_placed(
        store, schema, portals, tmp_path):
    import csv
    import json

    from analects.core.site import build_site
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    imported(store, schema, portals)
    ev, _, _ = add_event(store, schema.source_types, url="https://planning.example/x",
                         source_type="official_record", locator="Address",
                         quote="Address: Invented Farm, Nowhere", text="Address: Invented "
                         "Farm, Nowhere", published_at="2026-06-01")
    add_entity(store, schema, type_name="data_center", from_event=ev.id,
               fields={"name": "Invented Farm data centre", "country": "GB",
                       "region": "Scotland"}, rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    scope = scotland(store, schema)
    out = build_site(store, schema, tmp_path / "site", scope=scope)
    assert out["sites"] == 3 and out["located"] == 2
    site = tmp_path / "site"
    geo = json.loads((site / "sites.geojson").read_text())
    assert sorted(f["properties"]["name"] for f in geo["features"]) == \
        ["Larbert data centre", "South Gyle data centre"]
    assert geo["features"][0]["geometry"]["coordinates"] == [-3.843846, 56.03204]
    the_map = (site / "map.html").read_text()
    assert "leaflet@1.9.4" in the_map and "integrity=" in the_map
    assert "OpenStreetMap" in the_map and "Location not published (1)" in the_map
    assert "Invented Farm data centre" in the_map.split("Location not published")[1]
    rows = list(csv.DictReader((site / "applications.csv").open()))
    assert {r["reference"] for r in rows} == {"P/26/0237/FUL", "25/04239/PPP", "PPA-230-2794"}
    assert next(r for r in rows if r["reference"] == "P/26/0237/FUL")["objections"] == "7105"
    index = (site / "index.html").read_text()
    assert "map.html" in index and "7,106" in index        # objections, all applications


def test_councils_behind_one_front_door_share_its_refusal(store, schema, monkeypatch):
    # six Scottish councils' portals resolve to one Idox address, and it refused
    # them all at once (2026-09-27): asking the next one is not polite either
    from analects.core import polite
    monkeypatch.setattr(polite, "server_of", lambda host, replaying=False: "idox-front")
    visit = polite.Visit(store, None)
    visit.log("https://citydev-portal.edinburgh.gov.uk/x", ok=False,
              why="could not fetch: EOF occurred in violation of protocol")
    assert "refused earlier" in polite.Visit.refusal(visit,
                                                     "https://wam.highland.gov.uk/y")
    later = polite.Visit(store, None)
    assert "the same server" in later.refusal("https://pa.eastlothian.gov.uk/z")


def test_a_page_with_nothing_in_it_is_not_a_refusal(store, schema):
    # a scanned PDF was answered: its server is asked for the next page as usual
    from analects.core import polite
    visit = polite.Visit(store, None, replaying=True)
    visit.log("https://council.example/scan.pdf", ok=False,
              why="https://council.example/scan.pdf has no text in it (1 page(s) of PDF)")
    visit.log("https://council.example/gone", ok=False,
              why="https://council.example/gone returned 404")
    assert visit.refusal("https://council.example/next") is None
    assert polite.Visit(store, None, replaying=True).refusal("https://council.example/x") is None
    visit.log("https://council.example/y", ok=False, why="https://council.example/y returned 429")
    assert "refused" in polite.Visit(store, None, replaying=True).refusal(
        "https://council.example/z")


def test_a_kept_reading_is_filtered_again_when_reused(store, schema, portals, monkeypatch):
    # a reading kept before a rule was added must not bring back what the rule
    # now refuses: an email naming its sender was once kept, in Fife (D58)
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T09:00:00+00:00")
    imported(store, schema, portals)
    docs = application_url(FALKIRK, "documents")
    store.db.execute("UPDATE reads SET kept = kept || ? WHERE url LIKE '%activeTab=documents%' "
                     "AND ok=1", ("\n03 Sep 2026: EMAIL FROM INVENTED SENDER RE: SCREENING "
                                  "OPINION | https://edevelopment.falkirk.gov.uk/online/files/X/a.pdf",))
    store.commit()
    monkeypatch.setenv("ANALECTS_NOW", "2026-07-01T12:00:00+00:00")
    imported(store, schema, portals)
    blob = "\n".join(r[0] or "" for r in store.db.execute(
        "SELECT text FROM deferred UNION ALL SELECT quote FROM events"))
    assert "INVENTED SENDER" not in blob and docs


def test_figures_read_as_a_reader_writes_them():
    from analects.core.site import shown_value
    assert shown_value("acreage", "~46.752266000000006 acres") == "~18.92 ha (46.8 acres)"
    assert shown_value("capex", "GBP 2,100,000,000") == "£2.1bn"
    assert shown_value("capex", "~GBP 450,000,000") == "~£450m"
    assert shown_value("floorspace_m2", "~128,863 m2") == "~128,863 m²"
    assert shown_value("buildings", 2.0) == "2"
    assert shown_value("acreage", "~170.50245 acres") == "~69 ha (170.5 acres)"


def test_a_site_is_placed_in_its_nation_from_the_council_its_pages_name(store, schema,
                                                                       monkeypatch,
                                                                       tmp_path):
    # no page says "Scotland": the council does, and the pack's place list says
    # which nation that council is in (D59)
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url=FALKIRK + "&activeTab=map",
                         source_type="official_record", locator="Address",
                         quote="Glenbervie Nursery Stirling Road Larbert",
                         text="Address: Land To The North East Of Glenbervie Nursery "
                              "Stirling Road Larbert", published_at="2026-06-01")
    add_entity(store, schema, type_name="data_center", from_event=ev.id,
               fields={"name": "Larbert data centre", "locality": "Larbert"},
               rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    monkeypatch.setattr(fetching, "READER", replay(pages()))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    f = tmp_path / "apps.yaml"
    f.write_text(f"- site: Larbert data centre\n  applications: ['{FALKIRK}&activeTab=summary']\n")
    result = imported(store, schema, f)
    from analects.core.writes import resolve_ref
    rows = {r.property: (r.kind, r.method, r.v) for r in store.query(
        "SELECT property, kind, method, json_extract(value,'$.value') AS v FROM claims "
        "WHERE entity_id=? AND property IN ('region','country') AND status='merged'",
        (resolve_ref(store, schema, "Larbert data centre"),))}
    assert rows == {"region": ("derived", "council_in_scotland", "Scotland"),
                    "country": ("derived", "council_in_scotland", "GB")}
    assert any(d.get("property") == "region" for d in result.derived)
    assert schema.place_of("City of Edinburgh Council") == "Scotland"   # "The" optional
    assert schema.place_of("Loma County") is None


def test_this_machine_offline_is_not_a_server_refusing():
    """Review, slice 33: losing wifi made every host look like it refused, and
    left them all alone for 20 hours. No server was asked, so none refused."""
    from analects.core.polite import refused
    assert not refused("could not fetch https://council.example/a: <urlopen error "
                       "[Errno 8] nodename nor servname provided, or not known>")
    assert not refused("could not fetch https://x.example/: <urlopen error [Errno 51] "
                       "Network is unreachable>")
    assert refused("could not fetch https://x.example/: EOF occurred in violation")
    assert refused("https://x.example/ returned 403")


def test_the_earliest_application_places_the_site_whichever_is_read_first(store, schema):
    """Review, slice 33: the pin came from whichever application was imported
    first. A later-read, earlier-filed application now places the site again."""
    from analects.core.geo import locate
    from analects.core.read import get_entity
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://council.example/x",
                         source_type="official_record", locator="summary",
                         quote="Invented Loch data centre", text="Invented Loch data centre")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Loch data centre", "country": "GB"},
                      rejected_candidates="none").id

    def application(ref, filed, point):
        return add_entity(store, schema, type_name="permit", from_event=ev.id,
                          fields={"permit_number": ref, "filed_at": filed,
                                  "coordinates": point},
                          edges={"for": site}, rejected_candidates="none")

    application("26/0002/FUL", "2026-03-01", "56.1,-3.1")
    merge(store, all_=True, schema=schema, policy="auto")
    locate(store, schema, [site])
    merge(store, all_=True, schema=schema, policy="auto")
    application("24/0001/PAN", "2024-05-01", "56.2,-3.2")      # earlier, read later
    merge(store, all_=True, schema=schema, policy="auto")
    assert locate(store, schema, [site])[0]["coordinates"] == "56.2,-3.2"
    merge(store, all_=True, schema=schema, policy="auto")
    from analects.core.values import render_value
    state = get_entity(store, schema, site).state["coordinates"]
    assert render_value(state.current.stored) == "56.2,-3.2", "the earliest filed places it"
    assert locate(store, schema, [site]) == []                  # settled: nothing more


def test_an_application_moved_to_another_site_places_nothing_here(store, schema):
    """An application whose `for` this site was withdrawn belongs to another
    site: its point must not come back as this site's (D66g)."""
    from analects.core.geo import locate
    from analects.core.relations import add_relation
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://council.example/y",
                         source_type="official_record", locator="summary",
                         quote="Invented Quay data centre", text="Invented Quay data centre")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Quay data centre", "country": "GB"},
                      rejected_candidates="none").id
    permit = add_entity(store, schema, type_name="permit", from_event=ev.id,
                        fields={"permit_number": "24/0088/FUL", "filed_at": "2024-01-01",
                                "coordinates": "51.5,0.01"},
                        edges={"for": site}, rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    add_relation(store, schema, subject=permit, edge="for", object_=site,
                 from_event=ev.id, retract=True)
    merge(store, all_=True, schema=schema, policy="auto")
    assert locate(store, schema, [site]) == []


def test_an_older_withdrawal_read_late_does_not_unplace_a_site(store, schema):
    """Whether an application places a site is the engine's reading of its `for`,
    not the order the rows were read in (D58)."""
    from analects.core.geo import locate
    from analects.core.relations import add_relation
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://council.example/z",
                         source_type="official_record", locator="summary",
                         quote="Invented Dock data centre", text="Invented Dock data centre")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Dock data centre", "country": "GB"},
                      rejected_candidates="none").id
    permit = add_entity(store, schema, type_name="permit", from_event=ev.id,
                        fields={"permit_number": "26/0001/FUL", "filed_at": "2026-01-01",
                                "coordinates": "51.4,0.02"},
                        rejected_candidates="none").id
    new, _, _ = add_event(store, schema.source_types, url="https://council.example/z/2026",
                          source_type="official_record", locator="summary",
                          quote="26/0001/FUL Invented Dock", text="26/0001/FUL Invented Dock",
                          published_at="2026-03-01")
    add_relation(store, schema, subject=permit, edge="for", object_=site, from_event=new.id)
    merge(store, all_=True, schema=schema, policy="auto")
    old, _, _ = add_event(store, schema.source_types, url="https://council.example/z/2025",
                          source_type="official_record", locator="summary",
                          quote="not Invented Dock", text="not Invented Dock",
                          published_at="2025-03-01")
    add_relation(store, schema, subject=permit, edge="for", object_=site, from_event=old.id,
                 retract=True)
    merge(store, all_=True, schema=schema, policy="auto")
    from analects.core.read import held_values
    held = [v for v, _ in held_values(store, schema, permit, "for")]
    assert (site in held) == bool(locate(store, schema, [site]))


def test_planning_portal_forms_and_run_together_references_are_read():
    from analects.core.geo import grid_reference
    assert grid_reference("Easting (x) 510283 Northing (y) 179469") == (510283.0, 179469.0)
    assert grid_reference("National Grid Reference (NGR): 503477, 180470") == \
        (503477.0, 180470.0)
    assert grid_reference("SP492115") == (449200.0, 211500.0)
    assert grid_reference("TQ (51) 04273 83251") == (504273.0, 183251.0)
    # the pair after the label, not another pair before it
    assert grid_reference("Drawing 123456, 654321. NGR: 503477, 180470") == \
        (503477.0, 180470.0)


def test_one_sweep_reads_its_documents_as_one_visit(store, schema, tmp_path, monkeypatch):
    """Review, slice 33: each document had a visit of its own, so documents on
    one server were fetched back to back. One sweep is one visit, spaced."""
    from analects.core import polite
    from analects.core.config import load_config
    from analects.core.scopes import scope_add, sweep_record
    made = []
    real = polite.Visit.__init__

    def counted(self, *a, **k):
        made.append(1)
        real(self, *a, **k)

    monkeypatch.setattr(polite.Visit, "__init__", counted)
    monkeypatch.setattr(fetching, "READER", lambda url, t, m: "Invented Loch data centre: 40 MW")
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    scope_add(store, schema, "loch", type_name="data_center", where=["country=GB"],
              criteria="invented")
    sweep_record(store, schema, "loch", {
        "new_channels": [{"name": "press", "kind": "press"}],
        "checked": [{"channel": "press"}],
        "documents": [{"url": f"https://paper.example/{n}", "source_type": "reporting",
                       "mentions": [{"entity_text": "Invented Loch data centre",
                                     "type": "data_center", "property": "it_power_mw",
                                     "value": "40", "quote": "40 MW", "locator": "p1"}]}
                      for n in (1, 2, 3)]}, cfg=load_config())
    assert len(made) == 1
