"""Slice 37: MSPs, how they voted on the motions that matter, and what they
asked, from the Scottish Parliament's open data (D62).

The fixtures under tests/golden/sources/holyrood/ are INVENTED responses in the
Parliament's own shapes: invented MSPs, parties, seats, motions and questions.
Each member carries a decoy photograph and birth date that must never be read.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analects.core import fetch as fetching
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.holyrood import API, display, plain, split_name, voted_on

SOURCES = Path(__file__).resolve().parents[1] / "golden" / "sources" / "holyrood"
FILES = {"members": "members", "memberparties": "memberparties", "parties": "parties",
         "constituencies": "constituencies", "regions": "regions",
         "MemberElectionConstituencyStatuses": "MemberElectionConstituencyStatuses",
         "MemberElectionregionStatuses": "MemberElectionregionStatuses",
         "votesmotion?year=2026": "votesmotion-2026",
         "motionsquestionsanswersmotions": "motionsquestionsanswersmotions",
         "motionsquestionsanswersquestions?year=2026": "motionsquestionsanswersquestions-2026"}


def pages() -> dict[str, str]:
    return {f"{API}/{key}": (SOURCES / f"{name}.json").read_text(encoding="utf-8")
            for key, name in FILES.items()}


def replay(held: dict[str, str], asked: list[str] | None = None):
    def read(url, t, m):
        if asked is not None:
            asked.append(url)
        if url not in held:
            raise fetching.FetchError(f"{url} returned 404")
        return held[url]
    return read


@pytest.fixture
def parliament(monkeypatch, tmp_path, store, schema):
    asked: list[str] = []
    monkeypatch.setattr(fetching, "READER", replay(pages(), asked))
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    spec = tmp_path / "holyrood.yaml"
    spec.write_text("motions: [S7M-09001]\nsearch: [data centre]\nyears: [2026]\n")
    return {"spec": spec, "asked": asked}


def run(store, schema, spec):
    return run_import(store, schema, "holyrood", str(spec))


def person(store, pid: str) -> str:
    return store.query("SELECT entity_id FROM claims WHERE property="
                       "'scottish_parliament_person_id' AND json_extract(value, '$.value')=?",
                       (pid,))[0].entity_id


def claims(store, entity: str, prop: str) -> list[dict]:
    return [json.loads(r.value) | {"from": r.valid_from, "to": r.valid_to}
            for r in store.query("SELECT value, valid_from, valid_to FROM claims WHERE "
                                 "entity_id=? AND property=? AND status='merged' "
                                 "ORDER BY valid_from, created_at", (entity, prop))]


def values(store, entity: str, prop: str) -> list:
    return [c["value"] for c in claims(store, entity, prop)]


def vote(store, ref: str) -> str:
    return store.query("SELECT entity_id FROM claims WHERE property="
                       "'holyrood_motion_reference' AND json_extract(value, '$.value')=?",
                       (ref,))[0].entity_id


def casts(store, division: str) -> dict[str, str]:
    out = {}
    for r in store.query("SELECT entity_id, value FROM claims WHERE property='cast' AND "
                         "status='merged' AND json_extract(value, '$.value')=?", (division,)):
        out[values(store, r.entity_id, "name")[0]] = \
            json.loads(r.value)["attributes"]["decision"]
    return out


def statement(store, ref: str, venue: str) -> str:
    for r in store.query("SELECT entity_id FROM claims WHERE property IN "
                         "('holyrood_reference', 'in_answer_to') AND "
                         "json_extract(value, '$.value')=?", (ref,)):
        if values(store, r.entity_id, "venue") == [venue]:
            return r.entity_id
    raise AssertionError(f"no {venue} for {ref}")


# ------------------------------------------------------------------ reading


def test_the_parliaments_own_forms_are_read_as_it_writes_them():
    assert split_name("Brodie, Isla") == ("Brodie", "Isla")
    assert display({"ParliamentaryName": "Mackay, Ross", "PreferredName": "Ross"}) == \
        "Ross Mackay"
    assert plain("<p>that site&rsquo;s&nbsp;proposal</p>") == "that site’s proposal"
    assert voted_on("S7M-09001.2", ("S7M-09001",))
    assert not voted_on("S7M-090011", ("S7M-09001",))


def test_years_are_required_to_read_divisions_or_questions(store, schema, parliament,
                                                           tmp_path):
    spec = tmp_path / "noyears.yaml"
    spec.write_text("motions: [S7M-09001]\n")
    with pytest.raises(ImportFailed, match="years"):
        run(store, schema, spec)


# ------------------------------------------------------------------ members


def test_an_msp_is_named_with_their_party_and_seat_as_dated_spells(store, schema, parliament):
    run(store, schema, parliament["spec"])
    ross = person(store, "90002")
    assert values(store, ross, "name") == ["Ross Mackay"]
    assert values(store, ross, "aliases") == ["Mackay, Ross"]
    assert [(c["value"], c["from"], c["to"]) for c in claims(store, ross, "party")] == [
        ("Invented National Party", "2021-05-13", "2025-08-01"),
        ("Invented Unionist Party", "2025-08-01", None)]
    assert [(c["value"], c["from"], c["to"]) for c in claims(store, ross, "electoral_region")] \
        == [("Old Firth Region", "2021-05-13", "2026-05-06"),
            ("Firth and Glens", "2026-05-07", None)]
    assert values(store, ross, "seat_code") == ["S17009990", "S17009991"]
    assert values(store, ross, "status") == ["sitting"]
    isla = person(store, "90001")
    assert values(store, isla, "constituency") == ["Firthmouth"]
    assert values(store, isla, "house") == ["scottish_parliament"]


def test_two_msps_of_one_surname_are_two_people(store, schema, parliament):
    run(store, schema, parliament["spec"])
    assert person(store, "90002") != person(store, "90003")
    assert values(store, person(store, "90003"), "given_name") == ["Ruth"]


def test_a_seat_held_before_is_an_ended_spell(store, schema, parliament):
    """The Parliament marks a seat no longer held "Not Current" (2): it was held."""
    run(store, schema, parliament["spec"])
    cairns = person(store, "90005")
    assert [(c["value"], c["from"], c["to"]) for c in claims(store, cairns, "constituency")] \
        == [("Old Firth", "2011-05-05", "2026-05-06"), ("Glenside", "2026-05-07", None)]
    assert values(store, cairns, "status") == ["sitting"]


def test_a_former_member_is_named_only_when_a_row_read_names_them(store, schema, parliament):
    run(store, schema, parliament["spec"])
    ewan = person(store, "90004")                   # asked a question read
    assert values(store, ewan, "status") == ["former"]
    assert claims(store, ewan, "status")[0]["from"] == "2026-05-06"
    assert not store.query("SELECT 1 FROM claims WHERE property="
                           "'scottish_parliament_person_id' AND "
                           "json_extract(value, '$.value')='90099'")


def test_a_photograph_or_a_birth_date_is_never_read(store, schema, parliament):
    run(store, schema, parliament["spec"])
    for table, in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in store.db.execute(f"SELECT * FROM {table}"):
            text = " ".join(str(v) for v in row if isinstance(v, (str, int)))
            assert "decoy-photo" not in text and "1971-02-03" not in text, (table, text[:200])
    from analects.core.sources import capture_text
    for cap in store.query("SELECT source_id, sha FROM captures"):
        body = capture_text(store, cap.source_id, cap.sha) or ""
        assert "decoy" not in body and "GenderTypeID" not in body


# ------------------------------------------------------------------ divisions


def test_a_division_is_a_vote_with_every_member_who_voted(store, schema, parliament):
    result = run(store, schema, parliament["spec"])
    amendment = vote(store, "S7M-09001.2")
    assert values(store, amendment, "title") == \
        ["Invented Data Hall Moratorium (S7M-09001.2)"]
    assert values(store, amendment, "ayes") == [3] and values(store, amendment, "noes") == [2]
    # the Parliament states the result: quoted, not worked out
    [result_claim] = store.query("SELECT kind FROM claims WHERE entity_id=? AND "
                                 "property='result'", (amendment,))
    assert result_claim.kind == "stated" and values(store, amendment, "result") == ["passed"]
    assert values(store, amendment, "motion") == [
        "As an amendment to motion S7M-09001, leave out from “agrees” to end and insert "
        "“believes new data halls in Scotland must meet the highest environmental "
        "standards.”"]
    # "Not Voted" stores nothing: it is not an abstention
    assert casts(store, amendment) == {"Isla Brodie": "no", "Ross Mackay": "aye",
                                       "Ruth Mackay": "aye", "Alasdair Cairns": "aye"}
    assert {"division": "S7M-09001.2", "votes": 4} in result.derived


def test_the_motion_as_amended_is_voted_on_as_its_own_words(store, schema, parliament):
    run(store, schema, parliament["spec"])
    motion = vote(store, "S7M-09001")
    assert values(store, motion, "motion")[0].startswith(
        "That the Parliament agrees to a moratorium")
    assert casts(store, motion)["Isla Brodie"] == "abstain"
    assert casts(store, motion)["Shona Nairn"] == "abstain"


def test_a_division_on_another_motion_is_not_kept(store, schema, parliament):
    run(store, schema, parliament["spec"])
    assert not store.query("SELECT 1 FROM claims WHERE json_extract(value, '$.value') "
                           "LIKE '%Fisheries%'")
    kept = store.query("SELECT kept FROM reads WHERE url LIKE '%votesmotion%'")[0].kept
    assert "S7M-09999" not in kept and "decoy" not in kept


# ------------------------------------------------------------------ what they asked


def test_a_question_is_made_by_its_msp_and_its_answer_by_the_minister(store, schema,
                                                                       parliament):
    run(store, schema, parliament["spec"])
    question = statement(store, "S7W-09100", "holyrood_question")
    answer = statement(store, "S7W-09100", "holyrood_answer")
    assert values(store, question, "made_by") == [person(store, "90001")]
    assert values(store, answer, "made_by") == [person(store, "90005")]
    assert values(store, answer, "answers") == [question]
    assert values(store, answer, "quote") == [
        "The Scottish Government has made no assessment of the water use of that site’s "
        "proposal; it is a matter for the planning authority."]
    # an answerer the Parliament's members do not name is not guessed
    orphan = statement(store, "S7W-09101", "holyrood_answer")
    assert values(store, orphan, "made_by") == []
    # a question with no answer yet, and a question on something else
    assert statement(store, "S7O-09103", "holyrood_question")
    assert not store.query("SELECT 1 FROM claims WHERE json_extract(value, '$.value')="
                           "'S7W-09102'")


def test_a_motion_that_mentions_data_centres_is_a_statement_by_who_lodged_it(
        store, schema, parliament):
    run(store, schema, parliament["spec"])
    motion = statement(store, "S7M-09500", "holyrood_motion")
    assert values(store, motion, "made_by") == [person(store, "90003")]
    assert statement(store, "S7M-09001.1", "holyrood_motion")    # lodged, not divided


def test_a_second_run_reads_nothing_again_and_changes_nothing(store, schema, parliament):
    run(store, schema, parliament["spec"])
    parliament["asked"].clear()
    again = run(store, schema, parliament["spec"])
    assert parliament["asked"] == []
    assert set(again.counts()) == {"unchanged"}


def test_a_different_question_of_the_same_file_reads_it_again(store, schema, parliament,
                                                             tmp_path):
    run(store, schema, parliament["spec"])
    parliament["asked"].clear()
    spec = tmp_path / "other.yaml"
    spec.write_text("motions: [S7M-09999]\nsearch: [data centre]\nyears: [2026]\n")
    run(store, schema, spec)
    assert parliament["asked"] == [f"{API}/votesmotion?year=2026",
                                   f"{API}/motionsquestionsanswersmotions"]


def test_a_members_party_is_read_as_it_was_on_a_day(store, schema, parliament):
    """A past division is shown with the party held that day (D62)."""
    from analects.core.representatives import held_on
    run(store, schema, parliament["spec"])
    ross = person(store, "90002")
    assert held_on(store, ross, "party", "2024-01-01") == "Invented National Party"
    assert held_on(store, ross, "party", "2026-09-16") == "Invented Unionist Party"
    assert held_on(store, ross, "electoral_region", "2024-01-01") == "Old Firth Region"
