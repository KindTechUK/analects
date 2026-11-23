"""Slice 37: who represents a site, and how they voted on its application (D62).

A site's point says which ward, Holyrood constituency and region it lies in
(MapIt); Democracy Club says who was elected for the ward; a committee's minute
says who voted which way on the application. Every fixture is INVENTED: an
invented council, its invented councillors, and a minute that also names
officers, an agent and an objector ("Decoy…") who must never be stored.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

from analects.core import fetch as fetching
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.committee_votes import squash, titled_strangers
from analects.core.importers.councillors import API as DC, council_slug

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
POINT = "https://mapit.mysociety.org/point/4326/-3.5,56.1"
MINUTE = "https://firth.example/minutes/planning-2026-03-04.pdf"
FIRTH_2022 = DC + "?" + urlencode({"election_id": "local.firth.2022-05-05", "page_size": 100})
BY_ELECTIONS = DC + "?" + urlencode({"is_by_election": 1, "election_type": "local",
                                     "election_date_range_after": "2022-05-06",
                                     "filter_by_region": "UKM", "page_size": 100})


def pages() -> dict[str, str]:
    from .test_holyrood import pages as holyrood_pages
    return {**holyrood_pages(),
            POINT: (GOLDEN / "mapit" / "point-firth.json").read_text(),
            FIRTH_2022: (GOLDEN / "democracy-club" / "ballots-firth-2022.json").read_text(),
            BY_ELECTIONS: (GOLDEN / "democracy-club" / "by-elections.json").read_text(),
            MINUTE: (GOLDEN / "minutes" / "firth-planning-2026-03-04.txt").read_text()}


def replay(held: dict[str, str], asked: list[str]):
    def read(url, t, m):
        asked.append(url)
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    return read


def firth(store, schema) -> dict:
    """An invented Scottish site with a point, and its application to Firth Council."""
    from analects.core.scopes import scope_add
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    text = ("Invented Firth data centre, Firthmouth. Planning authority: Firth Council. "
            "Application 26/0001/PPP. Location 56.1,-3.5.")
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/site",
                         source_type="official_record", locator="summary",
                         quote="Invented Firth data centre, Firthmouth", text=text,
                         published_at="2026-01-10")
    site = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                      fields={"name": "Invented Firth data centre", "country": "GB",
                              "region": "Scotland", "planning_authority": "Firth Council",
                              "coordinates": "56.1,-3.5"},
                      rejected_candidates="none").id
    permit = add_entity(store, schema, type_name="permit", from_event=ev.id,
                        fields={"permit_number": "26/0001/PPP", "permit_type": "ppp",
                                "authority": "Firth Council", "title": "Invented data centre"},
                        edges={"for": site}, rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    scope_add(store, schema, "firth-sites", type_name="data_center",
              where=["country=GB", "region=Scotland"], criteria="invented")
    return {"site": site, "permit": permit}


@pytest.fixture
def firthshire(monkeypatch, tmp_path, store, schema):
    held = firth(store, schema)
    asked: list[str] = []
    monkeypatch.setattr(fetching, "READER", replay(pages(), asked))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    scope = tmp_path / "scope.yaml"
    scope.write_text("scope: firth-sites\n")
    holyrood = tmp_path / "holyrood.yaml"
    holyrood.write_text("motions: [S7M-09001]\nsearch: [data centre]\nyears: [2026]\n")
    return {**held, "scope": scope, "holyrood": holyrood, "asked": asked, "dir": tmp_path}


def values(store, entity: str, prop: str) -> list:
    return [json.loads(r.value)["value"] for r in store.query(
        "SELECT value FROM claims WHERE entity_id=? AND property=? AND status='merged' "
        "ORDER BY valid_from, created_at", (entity, prop))]


def councillor(store, dc_id: str) -> str:
    return store.query("SELECT entity_id FROM claims WHERE property="
                       "'democracy_club_person_id' AND json_extract(value, '$.value')=?",
                       (dc_id,))[0].entity_id


def no_decoy_anywhere(store) -> None:
    for table, in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in store.db.execute(f"SELECT * FROM {table}"):
            text = " ".join(str(v) for v in row if isinstance(v, (str, int)))
            assert "decoy" not in text.casefold(), (table, text[:200])
    from analects.core.sources import capture_text
    for cap in store.query("SELECT source_id, sha FROM captures"):
        assert "decoy" not in (capture_text(store, cap.source_id, cap.sha) or "").casefold()


# ------------------------------------------------------------------ areas


def test_a_site_no_source_places_in_a_council_gets_the_one_its_point_lies_in(
        store, schema, firthshire):
    """D66: where nothing quoted names the council, the council area MapIt puts
    the point in is derived, citing the point; a quoted council is never
    overridden (the other test)."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/second",
                         source_type="official_record", locator="p1",
                         quote="A second invented site at 56.1,-3.5",
                         text="A second invented site at 56.1,-3.5, beside the first.",
                         published_at="2026-01-11")
    second = add_entity(store, schema, type_name="data_center", from_event=ev.id,
                        fields={"name": "Second invented site", "country": "GB",
                                "region": "Scotland", "coordinates": "56.1,-3.5"},
                        rejected_candidates=firthshire["site"]).id
    merge(store, all_=True, schema=schema, policy="auto")
    run_import(store, schema, "areas", str(firthshire["scope"]))
    assert values(store, second, "planning_authority") == ["Firth Council"]
    [claim] = store.query("SELECT kind, method FROM claims WHERE entity_id=? AND "
                          "property='planning_authority'", (second,))
    assert (claim.kind, claim.method) == ("derived", "area_containing_point")


def test_a_site_is_placed_in_its_ward_constituency_and_region(store, schema, firthshire):
    result = run_import(store, schema, "areas", str(firthshire["scope"]))
    site = firthshire["site"]
    assert values(store, site, "council_ward") == ["Firthmouth and Kinloch (S13009991)"]
    assert values(store, site, "holyrood_constituency") == ["Firthmouth (S16009991)"]
    assert values(store, site, "holyrood_region") == ["Firth and the Glens (S17009991)"]
    # worked out from the site's own point, and says so
    [claim] = store.query("SELECT kind, method, inputs FROM claims WHERE entity_id=? AND "
                          "property='council_ward'", (site,))
    point = store.query("SELECT id FROM claims WHERE entity_id=? AND property="
                        "'coordinates'", (site,))[0].id
    assert (claim.kind, claim.method, json.loads(claim.inputs)) == \
        ("derived", "area_containing_point", [point])
    # and its UK Parliament constituency (D66); the council it lies in is not
    # claimed, because a source already names it
    assert values(store, site, "westminster_constituency") == ["Firth and Glen (S14009991)"]
    assert values(store, site, "planning_authority") == ["Firth Council"]
    # nobody is held for these seats yet, and the report says so
    [line] = [d for d in result.derived if d.get("site")]
    assert "S16009991" in line["no member held for"]


def test_a_site_with_no_point_is_reported_not_guessed(store, schema, firthshire):
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/other",
                         source_type="official_record", locator="summary",
                         quote="Invented Glen data centre", text="Invented Glen data centre")
    add_entity(store, schema, type_name="data_center", from_event=ev.id,
               fields={"name": "Invented Glen data centre", "country": "GB",
                       "region": "Scotland"}, rejected_candidates=firthshire["site"])
    merge(store, all_=True, schema=schema, policy="auto")
    result = run_import(store, schema, "areas", str(firthshire["scope"]))
    assert {"unplaced": "Invented Glen data centre",
            "why": "no point held: place it first (D58)"} in result.derived


# ------------------------------------------------------------------ councillors


def test_council_names_become_democracy_club_election_ids():
    assert council_slug("The City of Edinburgh Council") == "edinburgh"
    assert council_slug("Glasgow City Council") == "glasgow-city"
    assert council_slug("The Highland Council") == "highland"
    assert council_slug("Dumfries and Galloway Council") == "dumfries-and-galloway"
    assert council_slug("Comhairle nan Eilean Siar") == "na-h-eileanan-an-iar"


def test_the_councillors_elected_for_a_scopes_councils_are_named_by_ward(store, schema,
                                                                         firthshire):
    result = run_import(store, schema, "councillors", str(firthshire["scope"]))
    jean = councillor(store, "80001")
    assert values(store, jean, "name") == ["Jean Sutherland"]
    assert values(store, jean, "council") == ["Firth Council"]
    assert values(store, jean, "ward") == ["Firthmouth and Kinloch"]
    assert values(store, jean, "seat_code") == ["S13009991"]
    assert values(store, jean, "house") == ["council"]
    [status] = store.query("SELECT value, valid_from FROM claims WHERE entity_id=? AND "
                           "property='status'", (jean,))
    assert (json.loads(status.value)["value"], status.valid_from) == ("sitting", "2022-05-05")
    # a by-election since, and the record cannot say whose seat it filled
    kirsty = councillor(store, "80006")
    assert values(store, kirsty, "ward") == ["Glenside"]
    [by] = [d for d in result.derived if "by-elections" in d]
    assert by["by-elections"] == "Firth Council: 1 since 2022 (Glenside 2025-06-12)"
    # a candidate who lost holds no office; another council is not read
    no_decoy_anywhere(store)


LIST = "https://democracy.firth.example/mgWebService.asmx/GetCouncillorsByWard"


def test_a_councils_own_list_ends_the_seat_a_by_election_filled(store, schema, firthshire,
                                                                 monkeypatch):
    """D66: Glenside's by-election elected Kirsty Lamb, and the council's list no
    longer shows Hamish Doig, so his seat ends by the by-election. A name the list
    writes otherwise (Fiona Anne Brodie, Morag Reid-Fraser) ends nothing, and a
    ward with no by-election held ends nothing whatever its list says."""
    held = {**pages(), LIST: (GOLDEN / "moderngov" / "firth-wards.xml").read_text()}
    monkeypatch.setattr(fetching, "READER", replay(held, firthshire["asked"]))
    spec = firthshire["dir"] / "lists.yaml"
    spec.write_text("scope: firth-sites\nlists:\n  Firth Council: https://democracy.firth.example\n")
    # a list is checked against the councillors already held
    run_import(store, schema, "councillors", str(firthshire["scope"]))
    run_import(store, schema, "councillors", str(spec))
    hamish = councillor(store, "80004")
    ended = {r.property: r.valid_to for r in store.query(
        "SELECT property, valid_to FROM claims WHERE entity_id=? AND valid_to IS NOT NULL "
        "AND status='merged'", (hamish,))}
    assert ended == {"status": "2025-06-12", "ward": "2025-06-12", "council": "2025-06-12",
                     "house": "2025-06-12", "seat_code": "2025-06-12"}
    # citing the ward's lines of the council's own list
    [quote] = {r.quote for r in store.query(
        "SELECT e.quote FROM claims c JOIN events e ON e.id = c.event_id WHERE "
        "c.entity_id=? AND c.valid_to IS NOT NULL", (hamish,))}
    assert quote == ("Ward 2 - Glenside: Councillor Fiona Anne Brodie (Invented Party)\n"
                     "Ward 2 - Glenside: Councillor Kirsty Lamb (Invented Green Party)")
    for kept in ("80001", "80002", "80003", "80005", "80006"):
        assert not store.query("SELECT 1 FROM claims WHERE entity_id=? AND valid_to IS NOT "
                               "NULL", (councillor(store, kept),)), kept
    # read again, nothing more is ended
    again = run_import(store, schema, "councillors", str(spec))
    assert not again.counts().get("updated")
    no_decoy_anywhere(store)


def test_a_councillor_and_an_msp_of_one_surname_are_two_people(store, schema, firthshire):
    run_import(store, schema, "holyrood", str(firthshire["holyrood"]))
    run_import(store, schema, "councillors", str(firthshire["scope"]))
    fiona = councillor(store, "80005")
    isla = store.query("SELECT entity_id FROM claims WHERE property="
                       "'scottish_parliament_person_id' AND "
                       "json_extract(value, '$.value')='90001'")[0].entity_id
    assert fiona != isla


def test_a_site_is_joined_to_who_represents_it_by_code_not_name(store, schema, firthshire):
    """MapIt calls the region 'Firth and the Glens', the Parliament 'Firth and Glens'."""
    from analects.core.views import query_run
    for name, spec in (("holyrood", "holyrood"), ("councillors", "scope"),
                       ("areas", "scope")):
        run_import(store, schema, name, str(firthshire[spec]))
    got = query_run(store, schema, "representatives")
    rows = [dict(zip(got["columns"], r)) for r in got["rows"]]
    assert {(r["role"], r["name"]) for r in rows} == {
        ("councillor", "Jean Sutherland"), ("councillor", "Callum Reid"),
        ("councillor", "Morag Reid"), ("constituency MSP", "Isla Brodie"),
        ("regional MSP", "Ross Mackay"), ("regional MSP", "Ruth Mackay"),
        ("regional MSP", "Shona Nairn")}


# ------------------------------------------------------------------ committee votes


def transcription(tmp_path: Path, **change) -> Path:
    minute = (GOLDEN / "minutes" / "firth-planning-2026-03-04.txt").read_text()
    quote = minute[minute.index("Motion: To refuse"):minute.index("Decision:")].strip()
    entry = {"minute": MINUTE, "council": "Firth Council", "committee": "Planning Committee",
             "date": "2026-03-04", "item": "5", "application": "26/0001/PPP",
             "quote": quote,
             "motion": "To refuse planning permission in principle for the reasons that the "
                       "development would conflict with the local development plan.",
             "amendment": "To grant planning permission in principle subject to the "
                          "conditions set out in the report.",
             "for_motion": ["Sutherland", "M Reid", "Lamb"],
             "for_amendment": ["Doig", "C Reid"],
             "counts": {"motion": 3, "amendment": 2},
             "outcome": "motion_carried",
             "full_names": {"M Reid": "Morag Reid", "C Reid": "Callum Reid"}}
    entry.update(change)
    entry = {k: v for k, v in entry.items() if v is not None}
    import yaml
    path = tmp_path / "votes.yaml"
    path.write_text(yaml.safe_dump([entry], allow_unicode=True))
    return path


@pytest.fixture
def minute(store, schema, firthshire):
    run_import(store, schema, "councillors", str(firthshire["scope"]))
    return firthshire


def test_a_committee_vote_is_recorded_from_the_minute(store, schema, minute):
    result = run_import(store, schema, "committee-votes", str(transcription(minute["dir"])))
    assert result.counts() == {"created": 1}
    permit = minute["permit"]
    [vote] = values(store, permit, "decided_in")
    assert values(store, permit, "decision_level") == ["committee"]
    assert values(store, vote, "result") == ["motion_carried"]
    assert values(store, vote, "for_motion") == [3]
    assert values(store, vote, "for_amendment") == [2]
    assert values(store, vote, "motion")[0].startswith("To refuse planning permission")
    assert values(store, vote, "house") == ["council"]
    cast = {values(store, r.entity_id, "name")[0]: json.loads(r.value)["attributes"]["decision"]
            for r in store.query("SELECT entity_id, value FROM claims WHERE property='cast' "
                                 "AND json_extract(value, '$.value')=?", (vote,))}
    assert cast == {"Jean Sutherland": "motion", "Morag Reid": "motion",
                    "Kirsty Lamb": "motion", "Hamish Doig": "amendment",
                    "Callum Reid": "amendment"}
    [committee] = values(store, vote, "held_by")
    assert values(store, committee, "name") == ["Planning Committee, Firth Council"]


def test_the_minute_is_read_and_never_kept(store, schema, minute):
    run_import(store, schema, "committee-votes", str(transcription(minute["dir"])))
    assert MINUTE in minute["asked"]
    # the officers, the agent and the objector the minute names are nowhere
    no_decoy_anywhere(store)
    [read] = store.query("SELECT kept FROM reads WHERE url=?", (MINUTE,))
    assert read.kept is None


@pytest.mark.parametrize("change, refusal", [
    ({"quote": "On a division, there voted for the motion 4"}, "not in the minute"),
    ({"for_motion": ["Sutherland", "M Reid", "Lamb", "Doig"]}, "Doig is listed twice"),
    ({"motion": "To grant planning permission outright."}, "motion is not in the quote"),
    ({"for_amendment": ["Doig", "Macleod"]}, "Macleod is not in the quote"),
    ({"full_names": None}, "no councillor of Firth Council called M Reid"),
    ({"counts": {"motion": 4}}, "count for the motion"),
    ({"counts": {"motion": "six"}}, "must be a whole number"),
    ({"counts": {"motion": 5}}, "not how many are named for it"),
    ({"outcome": "carried"}, "outcome"),
])
def test_a_transcription_the_minute_does_not_bear_out_is_refused(store, schema, minute,
                                                                 change, refusal):
    path = transcription(minute["dir"], **change)
    with pytest.raises(ImportFailed, match=refusal):
        run_import(store, schema, "committee-votes", str(path))


def test_two_councillors_of_one_surname_need_a_full_name(store, schema, minute):
    minute_text = (GOLDEN / "minutes" / "firth-planning-2026-03-04.txt").read_text()
    quote = squash(minute_text[minute_text.index("On a division"):
                               minute_text.index("Decision:")])
    path = transcription(minute["dir"], quote=quote, motion=None, amendment=None,
                         for_motion=["Sutherland", "Reid", "Lamb"], for_amendment=["Doig"],
                         counts=None, full_names=None)
    with pytest.raises(ImportFailed, match="has 2 councillors called Reid"):
        run_import(store, schema, "committee-votes", str(path))


def test_a_quote_that_names_someone_not_voting_is_refused(store, schema, minute):
    minute_text = (GOLDEN / "minutes" / "firth-planning-2026-03-04.txt").read_text()
    quote = minute_text[minute_text.index("The Committee heard"):minute_text.index("Decision:")]
    with pytest.raises(ImportFailed, match="names someone who is not voting"):
        run_import(store, schema, "committee-votes",
                   str(transcription(minute["dir"], quote=quote)))
    assert titled_strangers("Mr A Aitken and Mr C Ballance", ["Aitken", "Ballance"]) == []


def test_a_minute_read_by_a_person_is_passed_as_text(store, schema, minute):
    text = minute["dir"] / "minute.txt"
    text.write_text((GOLDEN / "minutes" / "firth-planning-2026-03-04.txt").read_text())
    minute["asked"].clear()
    run_import(store, schema, "committee-votes",
               str(transcription(minute["dir"], text_file="minute.txt")))
    assert minute["asked"] == []
    assert values(store, minute["permit"], "decision_level") == ["committee"]


# ------------------------------------------------------------------ the public site


def everything(store, schema, firthshire):
    for name, spec in (("holyrood", "holyrood"), ("councillors", "scope"),
                       ("areas", "scope")):
        run_import(store, schema, name, str(firthshire[spec]))
    run_import(store, schema, "committee-votes", str(transcription(firthshire["dir"])))


def alias(store, schema, site: str, words: str) -> None:
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/press",
                         source_type="reporting", locator="p1", quote=words, text=words)
    add_claim(store, schema, entity_id=site, prop="aliases", raw=words, from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")


def test_a_committee_vote_adds_to_the_count_only_the_quotes_it_shows(store, schema,
                                                                       firthshire, tmp_path):
    """How it was made counts the motion an application page quotes, not every
    fact held about the vote (D66g)."""
    import re
    from analects.core.site import build_site
    everything(store, schema, firthshire)
    dest = tmp_path / "site"
    build_site(store, schema, dest, scope="firth-sites")
    made = (dest / "methods.html").read_text()
    total = int(re.search(r"Of the ([\d,]+) values quoted", made).group(1).replace(",", ""))
    quotes = sum(f.read_text().count("<blockquote>")
                 for d in ("site", "application") for f in (dest / d).glob("*.html"))
    assert 0 < total <= quotes


def test_the_site_names_representatives_for_what_they_did_in_office(store, schema,
                                                                     firthshire, tmp_path):
    from analects.core.site import build_site
    everything(store, schema, firthshire)
    build_site(store, schema, tmp_path / "site", scope="firth-sites")
    page = (tmp_path / "site" / "representatives.html").read_text()
    assert "Invented Data Hall Moratorium" in page
    assert page.index("S7M-09001.2</b>") < page.index("S7M-09001</b>")   # the order taken
    assert "not as lodged" in page
    assert "S7M-09001</b>, the motion as amended by S7M-09001.2" in page
    assert "As lodged, before those amendments, it read:" in page
    assert "Isla Brodie" in page and "abstained" in page
    assert "S7W-09100" in page and "Alasdair Cairns" in page             # asked, answered
    assert "Planning Committee, Firth Council" in page
    assert "For the motion: Jean Sutherland, Kirsty Lamb, Morag Reid." in page
    site = (tmp_path / "site" / "site" / f"{firthshire['site']}.html").read_text()
    assert "Who represents this site" in site
    assert "Ward: Firthmouth and Kinloch (S13009991)" in site
    assert "Isla Brodie</td><td>MSP for Firthmouth" in site
    assert "S7M-09001.2: against; S7M-09001 (as amended): abstained" in site
    assert "Ross Mackay</td><td>regional MSP for Firth and Glens" in site
    assert "Jean Sutherland</td><td>councillor for Firthmouth and Kinloch" in site
    app = (tmp_path / "site" / "application" / f"{firthshire['permit']}.html").read_text()
    assert "Who decides it: the council&#x27;s planning committee." in app
    assert "the motion carried: 3 for the motion, 2 for the amendment" in app
    sources = (tmp_path / "site" / "sources.html").read_text()
    assert "Scottish Parliament Copyright Licence" in sources and "CC BY 4.0" in sources
    # nobody the minute names who holds no office, and no photograph or birth date
    for f in (tmp_path / "site").rglob("*.*"):
        text = f.read_text()
        assert "decoy" not in text.casefold() and "1971-02-03" not in text, f


def test_an_office_holder_is_stepped_over_and_anyone_else_still_refuses_the_page(
        store, schema, firthshire, tmp_path):
    from analects.core.site import SiteError, build_site
    everything(store, schema, firthshire)
    alias(store, schema, firthshire["site"], "the Lord Provost's site, backed by Dr Isla Brodie")
    run_import(store, schema, "holyrood", str(firthshire["holyrood"]))
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, merge
    isla = store.query("SELECT entity_id FROM claims WHERE property="
                       "'scottish_parliament_person_id' AND "
                       "json_extract(value, '$.value')='90001'")[0].entity_id
    ev, _, _ = add_event(store, schema.source_types, url="https://firth.example/who",
                         source_type="official_record", locator="p1",
                         quote="Dr Isla Brodie", text="Dr Isla Brodie")
    add_claim(store, schema, entity_id=isla, prop="aliases", raw="Dr Isla Brodie",
              from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")
    build_site(store, schema, tmp_path / "ok", scope="firth-sites")
    alias(store, schema, firthshire["site"], "the field Mr Angus Neighbour farms")
    with pytest.raises(SiteError, match="names a person"):
        build_site(store, schema, tmp_path / "refused", scope="firth-sites")


def test_a_councillor_named_like_someone_held_is_set_aside_not_joined(store, schema,
                                                                       firthshire):
    """An MSP elected in 2026 may have sat on a council: one person, or two of one
    name. The name alone never decides it (D22)."""
    from analects.core.sources import add_event
    from analects.core.writes import add_claim, add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://parliament.example/m/1",
                         source_type="official_record", locator="member",
                         quote="Jean Sutherland MSP", text="Jean Sutherland MSP")
    msp = add_entity(store, schema, type_name="person", from_event=ev.id,
                     fields={"name": "Jean Sutherland", "surname": "Sutherland",
                             "house": "scottish_parliament",
                             "scottish_parliament_person_id": "99991"},
                     rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    result = run_import(store, schema, "councillors", str(firthshire["scope"]))
    assert {"namesake": "Jean Sutherland (Firth Council, Firthmouth and Kinloch)",
            "held": "Jean Sutherland"} in result.derived
    assert values(store, msp, "council") == []                 # nothing joined by name
    [lead] = store.query("SELECT reason, text FROM deferred WHERE entity_id=?", (msp,))
    assert lead.reason == "ambiguous_entity" and "democracy_club_person_id=80001" in lead.text
    # one person: the councillor's id is added to them, and the next run lands
    add_claim(store, schema, entity_id=msp, prop="democracy_club_person_id", raw="80001",
              from_event=ev.id)
    merge(store, all_=True, schema=schema, policy="auto")
    run_import(store, schema, "councillors", str(firthshire["scope"]))
    assert values(store, msp, "council") == ["Firth Council"]


def test_a_namesake_listed_as_separate_is_a_person_of_their_own(store, schema, firthshire):
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://parliament.example/m/2",
                         source_type="official_record", locator="member",
                         quote="Hamish Doig MSP", text="Hamish Doig MSP")
    msp = add_entity(store, schema, type_name="person", from_event=ev.id,
                     fields={"name": "Hamish Doig", "surname": "Doig",
                             "house": "scottish_parliament",
                             "scottish_parliament_person_id": "99992"},
                     rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    spec = firthshire["dir"] / "separate.yaml"
    spec.write_text("scope: firth-sites\nseparate: [80004]\n")
    run_import(store, schema, "councillors", str(spec))
    assert councillor(store, "80004") != msp


def test_a_statement_that_names_someone_without_office_is_linked_not_quoted(
        store, schema, firthshire, tmp_path):
    """A motion that agrees with a company's founder, by title: the page gives
    its reference and link, and withholds its words (D62)."""
    from analects.core.importers.holyrood import API
    from analects.core.site import build_site
    held = pages()
    body = json.loads(held[f"{API}/motionsquestionsanswersmotions"])
    body[3]["ItemText"] += " It agrees with Mr Angus Decoyfounder on data centres."
    held[f"{API}/motionsquestionsanswersmotions"] = json.dumps(body)
    fetching.READER = replay(held, [])
    everything(store, schema, firthshire)
    build_site(store, schema, tmp_path / "site", scope="firth-sites")
    page = (tmp_path / "site" / "representatives.html").read_text()
    assert "S7M-09500" in page and "Decoyfounder" not in page
    assert "its words name someone who holds no office" in page



# ------------------------------------------------------------------ review fixes


def site_with(store, schema, firthshire, tmp_path, change=None):
    """Everything imported, with the Parliament's files changed first if asked."""
    from analects.core.importers.holyrood import API
    from analects.core.site import build_site
    held = pages()
    if change:
        for key, edit in change.items():
            body = json.loads(held[f"{API}/{key}"])
            edit(body)
            held[f"{API}/{key}"] = json.dumps(body)
    fetching.READER = replay(held, [])
    everything(store, schema, firthshire)
    build_site(store, schema, tmp_path / "site", scope="firth-sites")
    return tmp_path / "site"


def test_a_merged_councillor_and_msp_is_shown_in_both_seats(store, schema, firthshire,
                                                            tmp_path):
    """Claims stay on the entity merged away: the page reads what the graph
    believes of the one kept, so the ward and the Holyrood seat both show."""
    from analects.core.identity import merge_entities
    from analects.core.writes import merge
    everything(store, schema, firthshire)
    isla = store.query("SELECT entity_id FROM claims WHERE property="
                       "'scottish_parliament_person_id' AND "
                       "json_extract(value, '$.value')='90001'")[0].entity_id
    merge(store, [merge_entities(store, merged_away=councillor(store, "80001"), kept=isla,
                                 from_event=None, why="one person: the councillor elected "
                                                      "to Holyrood (invented)").id])
    from analects.core.site import build_site
    build_site(store, schema, tmp_path / "site", scope="firth-sites")
    page = (tmp_path / "site" / "site" / f"{firthshire['site']}.html").read_text()
    assert "Isla Brodie</td><td>councillor for Firthmouth and Kinloch" in page
    assert "Isla Brodie</td><td>MSP for Firthmouth" in page
    assert "Jean Sutherland" not in page.split("Who represents this site")[1].split("</table>")[0]


def test_a_division_with_no_agenda_item_is_still_ordered_amendments_first(
        store, schema, firthshire, tmp_path):
    def strip(body):
        for row in body:
            row["Detail"].pop("MotionAgendaItemID", None)
    site = site_with(store, schema, firthshire, tmp_path, {"votesmotion?year=2026": strip})
    page = (site / "representatives.html").read_text()
    assert page.index("S7M-09001.2</b>") < page.index("S7M-09001</b>")
    assert "S7M-09001</b>, the motion as amended by S7M-09001.2" in page


def test_a_title_that_reads_like_a_person_gives_way_to_its_reference(store, schema,
                                                                     firthshire, tmp_path):
    def retitle(body):
        for row in body:
            row["Motion"]["Title"] = "Don't Miss Out on Data Hall Investment"
    site = site_with(store, schema, firthshire, tmp_path, {"votesmotion?year=2026": retitle})
    page = (site / "representatives.html").read_text()
    assert "Miss Out" not in page and "<h3>S7M-09001 — " in page


def test_what_the_pages_quote_is_on_the_sources_page(store, schema, firthshire, tmp_path):
    site = site_with(store, schema, firthshire, tmp_path)
    sources = (site / "sources.html").read_text()
    for url in ("motionsquestionsanswersquestions?year=2026", "votesmotion?year=2026",
                "/api/members", "planning-2026-03-04.pdf", "candidates.democracyclub.org.uk"):
        assert url in sources, url


def test_a_commons_division_is_not_read_for_these_pages(store, schema, firthshire):
    from analects.core.representatives import votes
    from analects.core.sources import add_event
    from analects.core.views import _connect, ensure
    from analects.core.writes import add_entity, merge
    everything(store, schema, firthshire)
    ev, _, _ = add_event(store, schema.source_types, url="https://votes.example/d/1",
                         source_type="official_record", locator="division 1",
                         quote="Division 1", text="Division 1: an invented Commons division")
    commons = add_entity(store, schema, type_name="vote", from_event=ev.id,
                         fields={"division_id": "1", "title": "Division 1",
                                 "date": "2026-01-01", "house": "commons"},
                         rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    ensure(store, schema)
    held = votes(_connect(store, schema), set())
    assert commons not in {v["id"] for v in held}
    assert {v["house"] for v in held} == {"scottish_parliament", "council"}


def test_a_pair_listed_as_separate_is_recorded_even_beside_another_candidate(
        store, schema, firthshire):
    """With a second, fuzzy candidate the record waits; when a person accepts it,
    the pair already ruled on is recorded too, so it is never proposed again."""
    from analects.core.sources import add_event
    from analects.core.writes import add_entity, merge
    ev, _, _ = add_event(store, schema.source_types, url="https://parliament.example/m/3",
                         source_type="official_record", locator="members",
                         quote="Hamish Doig MSP; Hamish J Doig MSP",
                         text="Hamish Doig MSP; Hamish J Doig MSP")
    msp = add_entity(store, schema, type_name="person", from_event=ev.id,
                     fields={"name": "Hamish Doig", "surname": "Doig",
                             "house": "scottish_parliament",
                             "scottish_parliament_person_id": "99993"},
                     rejected_candidates="none").id
    other = add_entity(store, schema, type_name="person", from_event=ev.id,
                       fields={"name": "Hamish J Doig", "surname": "Doig",
                               "house": "scottish_parliament",
                               "scottish_parliament_person_id": "99994"},
                       rejected_candidates=msp).id
    merge(store, all_=True, schema=schema, policy="auto")
    spec = firthshire["dir"] / "separate.yaml"
    spec.write_text("scope: firth-sites\nseparate: [80004]\n")
    waiting = run_import(store, schema, "councillors", str(spec))
    assert [r.outcome for r in waiting.records
            if r.subject == "Hamish Doig (Glenside)"] == ["deferred"]
    run_import(store, schema, "councillors", str(spec),
               accept_new=["Hamish Doig (Glenside)"])
    doig = councillor(store, "80004")
    assert doig not in (msp, other)
    ruled = {(r.a_id, r.b_id) for r in store.query(
        "SELECT a_id, b_id FROM decisions WHERE kind='different_from'")}
    assert (doig, msp) in ruled or (msp, doig) in ruled


def test_an_empty_transcription_says_so(store, schema, minute):
    path = minute["dir"] / "empty.yaml"
    path.write_text("[]\n")
    with pytest.raises(ImportFailed, match="no decision recorded: the file lists none"):
        run_import(store, schema, "committee-votes", str(path))


def test_an_english_point_is_placed_in_its_district_or_london_ward():
    """D66b: MapIt names England's wards as district, London borough or
    metropolitan wards. Invented areas."""
    from analects.core.importers.areas import AREAS, area_rows
    body = {"1": {"type": "DIW", "name": "Invented Ward", "codes": {"gss": "E05999991"}},
            "2": {"type": "LBW", "name": "Invented London Ward", "codes": {"gss": "E05999992"}},
            "3": {"type": "WMC", "name": "Invented Constituency", "codes": {"gss": "E14999991"}},
            "4": {"type": "CTY", "name": "Invented County Council", "codes": {"gss": "E10999991"}}}
    rows = area_rows(body)
    props = {AREAS[kind.rsplit("(", 1)[1].rstrip(")")][1] for kind, _ in rows}
    assert props == {"council_ward", "westminster_constituency"}
    assert ("District ward (DIW)", "Invented Ward, E05999991") in rows


def test_a_sections_name_is_escaped_on_the_representatives_page():
    from analects.core.representatives import representatives_page
    page = representatives_page({}, [], [], {}, "2026-11-10",
                                sections=["Scotland", "<img src=x onerror=alert(1)>"])
    assert "<img" not in page and "&lt;img" in page
