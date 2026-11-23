"""Slice 36: who is behind a company, from the Companies House API (D61).

An applicant SPV is controlled by a company, which is controlled by another,
and so on up to a company registered outside the UK. The fixtures under
tests/golden/sources/companies-house-api/ are INVENTED responses in the API's
own shapes: invented companies and numbers, and invented people (every one of
them named "Decoy…") whose names must never reach the graph (D29b).
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from analects.core import fetch as fetching
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.companies_house_api import (API, nature, norm_name,
                                                   parse_company_row, psc_rows, uk_number)

SOURCES = Path(__file__).resolve().parents[1] / "golden" / "sources" / "companies-house-api"


def pages() -> dict[str, str]:
    """Every URL the run asks for, and the invented response it gets."""
    out = {}
    for f in SOURCES.glob("*.json"):
        stem = f.stem
        if stem.startswith(("search-", "family-")):
            continue
        number, _, part = stem.partition("-")
        url = f"{API}/company/{number}" + {
            "": "", "psc": "/persons-with-significant-control?items_per_page=100",
            "officers": "/officers?items_per_page=100"}[part]
        out[url] = f.read_text()
    out[f"{API}/search/companies?q={quote('Invented Firth DC Project 1 Ltd.')}"
        "&items_per_page=20"] = (SOURCES / "search-firth-project-1.json").read_text()
    out[f"{API}/search/companies?q={quote('Invented Glen Energy Ltd')}"
        "&items_per_page=20"] = (SOURCES / "search-glen.json").read_text()
    out[f"{API}/advanced-search/companies?company_name_includes="
        f"{quote('INVENTED FIRTH DC PROJECT')}&size=100"] = \
        (SOURCES / "family-firth.json").read_text()
    return out


def replay(held: dict[str, str], asked: list[str] | None = None):
    def read(url, t, m):
        if asked is not None:
            asked.append(url)
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    return read


def firth(store, schema):
    """An invented Scottish site whose permit names an SPV as its applicant
    (with the trailing dot a portal gave it), and a developer the register has
    no exact match for."""
    from analects.core.scopes import scope_add
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    from analects.core.relations import add_relation
    text = ("Invented Firth data centre, Firthmouth. Applicant: Invented Firth DC Project 1 "
            "Ltd. Developer: Invented Glen Energy Ltd.")
    ev, _, _ = add_event(store, schema.source_types, url="https://council.example/firth",
                         source_type="official_record", locator="summary",
                         quote="Invented Firth data centre, Firthmouth", text=text,
                         published_at="2026-06-01")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Firth data centre", "country": "GB",
                              "region": "Scotland"}, rejected_candidates="none").id
    permit = add_entity(store, schema, type_name="permit", from_event=ev.id,
                        fields={"permit_number": "26/0001/PPP", "permit_type": "ppp"},
                        edges={"for": site}, rejected_candidates="none").id
    spv = add_entity(store, schema, type_name="organisation", from_event=ev.id,
                     fields={"name": "Invented Firth DC Project 1 Ltd.", "type": "company"},
                     rejected_candidates="none").id
    glen = add_entity(store, schema, type_name="organisation", from_event=ev.id,
                      fields={"name": "Invented Glen Energy Ltd", "type": "company"},
                      rejected_candidates="none").id
    add_relation(store, schema, subject=permit, edge="applicant", object_=spv,
                 from_event=ev.id)
    add_relation(store, schema, subject=site, edge="developer", object_=glen,
                 from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "firth-sites", type_name="data_center",
              where=["country=GB", "region=Scotland"], criteria="invented")
    return {"site": site, "spv": spv, "glen": glen}


@pytest.fixture
def register(monkeypatch, tmp_path, store, schema):
    held = firth(store, schema)
    asked: list[str] = []
    monkeypatch.setattr(fetching, "READER", replay(pages(), asked))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    spec = tmp_path / "companies.yaml"
    spec.write_text("scope: firth-sites\nfamilies: [INVENTED FIRTH DC PROJECT]\n")
    return {**held, "spec": spec, "asked": asked}


def run(store, schema, spec):
    return run_import(store, schema, "companies-house-api", str(spec))


def edges(store, subject: str) -> list[dict]:
    return [json.loads(r.value) | {"from": r.valid_from, "to": r.valid_to}
            for r in store.query("SELECT value, valid_from, valid_to FROM claims WHERE "
                                 "entity_id=? AND property='controlled_by' AND "
                                 "status='merged'", (subject,))]


def value(store, entity: str, prop: str):
    rows = store.query("SELECT value FROM claims WHERE entity_id=? AND property=? AND "
                       "status='merged' ORDER BY recorded_at", (entity, prop))
    return [json.loads(r.value)["value"] for r in rows]


def entity(store, number: str) -> str:
    return store.query("SELECT entity_id FROM claims WHERE property='companies_house_id' "
                       "AND json_extract(value, '$.value')=?", (number,))[0].entity_id


# ------------------------------------------------------------------ reading


def test_a_response_is_reduced_to_rows_and_no_individual_is_named():
    body = json.loads((SOURCES / "SC700000-psc.json").read_text())
    rows = psc_rows(body)
    assert rows[0] == ("Company with significant control",
                       "INVENTED FIRTH HOLDINGS LTD; company number 09999990; owns more than "
                       "50% but less than 75% of the shares; holds more than 50% but less "
                       "than 75% of the voting rights; notified 2024-02-01")
    assert ("Individual with significant control",
            "has the right to appoint and remove directors; notified 2024-02-01") in rows
    assert "Decoy" not in json.dumps(rows)
    assert parse_company_row(rows[0][1])["attributes"] == {"shares": "50-75", "votes": "50-75"}
    assert nature("significant-influence-or-control-as-trust")[0] == \
        {"as": "trust", "significant_influence": "yes"}
    assert uk_number({"registration_number": "B999999", "country_registered": "Luxembourg"}) \
        is None
    assert norm_name("Invented Firth DC Project 1 Ltd.") == \
        norm_name("INVENTED FIRTH DC PROJECT 1 LIMITED")


# ------------------------------------------------------------------ the chain


def test_the_chain_is_followed_up_to_a_company_registered_elsewhere(store, schema, register):
    result = run(store, schema, register["spec"])
    # the applicant the portal named is the company the register holds
    assert entity(store, "SC700001") == register["spv"]
    dc, holdings = entity(store, "SC700000"), entity(store, "09999990")
    [up] = edges(store, register["spv"])
    assert up["value"] == dc and up["from"] == "2024-03-01"
    assert up["attributes"] == {"shares": "75-100", "votes": "75-100",
                                "appoints_directors": "yes"}
    assert edges(store, dc)[0]["value"] == holdings
    [abroad] = edges(store, holdings)
    assert abroad["attributes"] == {"shares": "75-100", "as": "firm"}
    assert not value(store, abroad["value"], "companies_house_id")      # not on the register
    chains = [d["chain"] for d in result.derived if "chain" in d]
    assert chains == ["INVENTED FIRTH DC LTD → INVENTED "
                      "FIRTH HOLDINGS LTD → FIRTH CAPITAL S.A R.L. (registered at Registre "
                      "de Commerce et des Sociétés, Luxembourg as B999999)"]
    # the register's own spelling and its previous name are aliases of the name
    # the portal gave
    assert value(store, register["spv"], "aliases") == ["INVENTED FIRTH DC PROJECT 1 LTD",
                                                        "INVENTED FIRTH SPV A LTD"]
    assert value(store, register["spv"], "sic_codes") == ["63110"]


def test_people_are_counted_and_never_named(store, schema, register):
    run(store, schema, register["spec"])
    dc, holdings = entity(store, "SC700000"), entity(store, "09999990")
    assert value(store, dc, "individual_controllers") == [1]
    assert value(store, dc, "individual_control") == \
        ["has the right to appoint and remove directors"]
    assert value(store, holdings, "individual_controllers") == [1]   # protected: counted
    assert value(store, register["spv"], "individual_controllers") == [0]
    assert value(store, register["spv"], "active_directors") == [2]
    assert value(store, dc, "active_directors") == [1]              # one resigned
    # no name, from any person record, anywhere in the graph
    for table, in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in store.db.execute(f"SELECT * FROM {table}"):
            text = " ".join(str(v) for v in row if isinstance(v, (str, int)))
            assert "decoy" not in text.casefold(), (table, text[:200])
    from analects.core.sources import capture_text
    for cap in store.query("SELECT source_id, sha FROM captures"):
        assert "decoy" not in (capture_text(store, cap.source_id, cap.sha) or "").casefold()


def test_a_sibling_is_added_only_when_its_own_record_names_the_parent(store, schema,
                                                                      register):
    result = run(store, schema, register["spec"])
    assert [d["sibling"] for d in result.derived if "sibling" in d] == \
        ["INVENTED FIRTH DC PROJECT 2 LTD"]
    sibling = entity(store, "SC700002")
    assert edges(store, sibling)[0]["value"] == entity(store, "SC700000")
    # the look-alike is controlled by someone else: read, and not added
    assert not store.query("SELECT 1 FROM claims WHERE property='companies_house_id' AND "
                           "json_extract(value, '$.value')='SC700009'")
    [lead] = store.query("SELECT text, reason FROM deferred WHERE entity_id=?", (sibling,))
    assert lead.reason == "no_site" and "no site is known for it yet" in lead.text


def test_a_sibling_already_held_without_its_number_does_not_hold_the_chain_back(
        store, schema, register):
    """The real run: sibling SPVs a portal named were in the graph without their
    numbers, and a parent named like them was deferred as possibly the same. Each
    company's own record is read first, so the numbers tell them apart."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://council.example/other",
                         source_type="official_record", locator="details",
                         quote="Invented Firth DC Project 2 Ltd",
                         text="Applicant: Invented Firth DC Project 2 Ltd")
    add_entity(store, schema, type_name="organisation", from_event=ev.id,
               fields={"name": "Invented Firth DC Project 2 Ltd", "type": "company"},
               rejected_candidates="none")
    merge(store, all_=True, schema=schema, policy="auto")
    result = run(store, schema, register["spec"])
    assert not [r for r in result.records if r.outcome == "deferred"]
    assert edges(store, register["spv"])[0]["value"] == entity(store, "SC700000")


def test_a_name_the_register_does_not_match_exactly_is_a_lead(store, schema, register):
    result = run(store, schema, register["spec"])
    assert [d["unmatched"] for d in result.derived if "unmatched" in d] == \
        ["Invented Glen Energy Ltd"]
    [lead] = store.query("SELECT reason FROM deferred WHERE entity_id=?", (register["glen"],))
    assert lead.reason == "unsourced"
    assert not value(store, register["glen"], "companies_house_id")


def test_a_second_run_reads_nothing_again_and_changes_nothing(store, schema, register):
    run(store, schema, register["spec"])
    before = store.db.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    asked = len(register["asked"])
    again = run(store, schema, register["spec"])
    assert len(register["asked"]) == asked and again.reused > 0
    assert store.db.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == before


def test_the_path_from_a_site_to_who_is_behind_it(store, schema, register):
    run(store, schema, register["spec"])
    from analects.mcp.server import handle_read
    out = handle_read("path", entity="Invented Firth data centre",
                      to="INVENTED FIRTH HOLDINGS LTD")
    assert out["ok"], out
    assert "controlled_by" in out["text"] and "shares=75-100" in out["text"]


# ------------------------------------------------------------------ the key


def test_without_a_key_nothing_is_asked(store, schema, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "READER", None)
    monkeypatch.delenv("COMPANIES_HOUSE_API_KEY", raising=False)
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    spec = tmp_path / "c.yaml"
    spec.write_text("companies: ['SC700001']\n")
    with pytest.raises(ImportFailed, match="COMPANIES_HOUSE_API_KEY"):
        run(store, schema, spec)


def test_the_key_goes_in_a_header_to_that_host_alone(monkeypatch):
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen[request.full_url] = dict(request.header_items())
            raise fetching.FetchError("stop")

    monkeypatch.setattr(fetching, "_opener", lambda: Opener())
    monkeypatch.setenv("COMPANIES_HOUSE_API_KEY", "invented-key")
    for url in (f"{API}/company/SC700001", "https://council.example/page"):
        with pytest.raises(fetching.FetchError):
            fetching._read(url, 5, 1000)
    import base64
    assert seen[f"{API}/company/SC700001"]["Authorization"] == \
        "Basic " + base64.b64encode(b"invented-key:").decode()
    assert "Authorization" not in seen["https://council.example/page"]
    assert "invented-key" not in "".join(seen)                    # never in a URL


def test_the_register_has_its_own_limits(store, monkeypatch):
    from analects.core import polite
    monkeypatch.setitem(polite.HOST_LIMITS, "api.company-information.service.gov.uk",
                        {"pause": 0.6, "daily": 2})
    visit = polite.Visit(store, replaying=True)
    for _ in range(2):
        visit.log(f"{API}/company/SC700001", ok=True, kept="x")
    assert "its own limit allows (2)" in visit.refusal(f"{API}/company/SC700002")


def test_the_site_shows_who_is_behind_and_names_no_one(store, schema, register, tmp_path):
    from analects.core.site import build_site
    run(store, schema, register["spec"])
    from analects.core.scopes import scope_add
    scope_add(store, schema, "firth-public", type_name="data_center",
              where=["country=GB", "region=Scotland"], criteria="invented")
    build_site(store, schema, tmp_path / "site", scope="firth-public")
    page = (tmp_path / "site" / "companies.html").read_text()
    assert "INVENTED FIRTH HOLDINGS LTD" in page and "SC700001" in page
    assert "1 individual (has the right to appoint and remove directors)" in page
    assert "named on the register" in page
    assert "INVENTED FIRTH DC PROJECT 2 LTD" in page          # the sibling, no site yet
    assert "Invented Glen Energy Ltd" in page                 # not yet traced
    site = next((tmp_path / "site" / "site").glob("*.html")).read_text()
    assert "Behind Invented Firth DC Project 1 Ltd.: INVENTED FIRTH DC LTD" in site
    pages = "\n".join(f.read_text() for f in (tmp_path / "site").rglob("*.html"))
    assert "decoy" not in pages.casefold()


def test_a_key_in_the_env_file_beside_kg_yaml(store, tmp_path, monkeypatch):
    monkeypatch.delenv("COMPANIES_HOUSE_API_KEY", raising=False)
    assert fetching.credential_for(f"{API}/company/1") == ("COMPANIES_HOUSE_API_KEY", None)
    (tmp_path / ".env").write_text("# a comment\nexport COMPANIES_HOUSE_API_KEY='from-file'\n")
    assert fetching.credential_for(f"{API}/company/1")[1] == "from-file"
    monkeypatch.setenv("COMPANIES_HOUSE_API_KEY", "from-env")         # the environment wins
    assert fetching.credential_for(f"{API}/company/1")[1] == "from-env"
    assert fetching.credential_for("https://council.example/") is None


def test_the_key_is_not_carried_over_a_redirect(monkeypatch):
    """Review, slice 36: urllib copies ordinary headers onto a redirected
    request, so a 30x would have sent the key to another host."""
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen["redirected"] = dict(request.headers)
            seen["unredirected"] = dict(request.unredirected_hdrs)
            raise fetching.FetchError("stop")

    monkeypatch.setattr(fetching, "_opener", lambda: Opener())
    monkeypatch.setenv("COMPANIES_HOUSE_API_KEY", "invented-key")
    with pytest.raises(fetching.FetchError):
        fetching._read(f"{API}/company/SC700001", 5, 1000)
    assert "Authorization" in seen["unredirected"]
    assert "Authorization" not in seen["redirected"]


def test_a_public_page_shows_only_what_is_reviewed_and_not_kept_local(store, schema,
                                                                     register, tmp_path):
    """Review, slice 36: the page named a company kept local, and one waiting
    for review. Every step is now filtered as the other pages are."""
    from analects.core.bundles import keep_local
    from analects.core.scopes import scope_add
    from analects.core.site import build_site
    run(store, schema, register["spec"])
    keep_local(store, [entity(store, "09999990")], "not ready to publish")
    scope_add(store, schema, "firth-public", type_name="data_center",
              where=["country=GB", "region=Scotland"], criteria="invented")
    build_site(store, schema, tmp_path / "site", scope="firth-public")
    page = (tmp_path / "site" / "companies.html").read_text()
    assert "INVENTED FIRTH DC LTD" in page
    assert "INVENTED FIRTH HOLDINGS LTD" not in page and "FIRTH CAPITAL" not in page


def test_each_run_reports_only_itself(store, schema, register, tmp_path):
    """Review, slice 36: the importer outlives a run in the MCP server, and a
    dry run or a failed one left its report behind for the next."""
    from analects.core.importers.companies_house_api import IMPORTER
    IMPORTER.report = {"unread": ["https://stale.example/: from an earlier run"]}
    result = run(store, schema, register["spec"])
    assert not [d for d in result.derived if "stale.example" in d.get("unread", "")]
