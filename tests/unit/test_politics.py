"""Slice 8: votes, the register of interests, and names the resolver may split.

Everything here runs against captured real responses from the Parliament APIs.
Real people are only ever written from real sources (D29b), so a test that needs
an MP uses one, and a test that needs a fact about them reads it out of the file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analects.core.importers import ImportFailed, run_import
from analects.core.importers.interests import _donor_op
from analects.core.importers.votes import _header
from analects.core.read import get_entity, render_entity
from analects.core.resolve import find, name_parts, query_record
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
MEMBER = GOLDEN / "members-api" / "4030.json"
INTERESTS = GOLDEN / "interests-api" / "4030-interests.json"
MEMBER_VOTING = GOLDEN / "commonsvotes-api" / "4030-membervoting.json"
DIVISION = GOLDEN / "commonsvotes-api" / "division-2417.json"
PUBLISHED = "2026-09-21"


def run(store, schema, name, path, **kw):
    kw.setdefault("published_at", PUBLISHED)
    return run_import(store, schema, name, str(path), **kw)


def outcomes(result):
    return {o.outcome for o in result.records}


def view(store, schema, entity, **kw):
    return get_entity(store, schema, resolve_ref(store, schema, entity), **kw)


def value(store, schema, entity, prop, **kw):
    state = view(store, schema, entity, **kw).state.get(prop)
    current = state.current if state else None
    return current.stored.get("value") if current else None


def decisions(store, schema, entity, edge="cast"):
    """Every `decision=` attribute on an entity's relations, as stored."""
    edges = view(store, schema, entity).out_edges
    return {(json.loads(e.claim.value).get("attributes") or {}).get("decision")
            for v in edges[edge].events for e in v.evidence}


# --------------------------------------------------------------- the register


def test_a_register_entry_becomes_an_interest(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    result = run(store, schema, "parliament-interests", INTERESTS)
    assert "created" in outcomes(result)
    entry = "Neil Hudgell Limited - £3,000.00"
    assert value(store, schema, entry, "category") == "donation"
    assert value(store, schema, entry, "register_entry_id") == "14381"


def test_money_keeps_the_currency_the_register_used(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    stored = view(store, schema, "Neil Hudgell Limited - £3,000.00") \
        .state["value"].current.stored
    assert stored["currency"] == "GBP" and stored["value"] == 3000.0


def test_a_company_donor_becomes_an_organisation_with_its_registered_number(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    assert value(store, schema, "Neil Hudgell Limited", "companies_house_id") == "07078429"
    assert "donor" in view(store, schema, "Neil Hudgell Limited - £3,000.00").out_edges


def test_an_individual_donor_stays_text(store, schema):
    """The pack's own resolution note: do not make entities for individuals."""
    assert _donor_op({"DonorStatus": "Individual", "DonorName": "Dominic Mathon"}) is None
    assert _donor_op({"DonorStatus": "Company", "DonorName": "Acme Ltd"})["type"] \
        == "organisation"


def test_a_payer_is_not_a_donor(store, schema):
    """An employment entry names who paid; that is not a donation."""
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    entry = "Guest Panellist - Hat Trick Productions Ltd"
    assert value(store, schema, entry, "payer_name") == "Hat Trick Productions Ltd"
    assert value(store, schema, entry, "donor_name") is None
    assert "donor" not in view(store, schema, entry).out_edges


def test_a_child_entry_points_at_its_parent(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    child = "Payment expected for services on 14 May 2026 - £1,500.00"
    assert "part_of" in view(store, schema, child).out_edges


def test_party_from_a_register_is_dated_to_the_day_it_was_published(store, schema):
    """A `valid_range` value with no beginning could never be superseded."""
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    entity = resolve_ref(store, schema, "Karl Turner")
    rows = store.query("SELECT * FROM claims WHERE entity_id=? AND property='party'",
                       (entity,))
    assert rows and all(r.valid_from for r in rows)


def test_importing_the_register_twice_changes_nothing(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-interests", INTERESTS)
    again = run(store, schema, "parliament-interests", INTERESTS)
    assert outcomes(again) == {"unchanged"}


# ------------------------------------------------------------------- the votes


def test_a_vote_is_an_entity_and_casting_it_is_a_relation(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-votes", MEMBER_VOTING)
    division = "Terminally Ill Adults (End of Life) Bill: Second Reading"
    assert value(store, schema, division, "division_id") == "2428"
    assert value(store, schema, division, "ayes") == 270
    assert "no" in decisions(store, schema, "Karl Turner")


def test_the_result_is_derived_from_the_counts_not_stated(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    run(store, schema, "parliament-votes", MEMBER_VOTING)
    entity = resolve_ref(store, schema,
                         "Terminally Ill Adults (End of Life) Bill: Second Reading")
    rows = store.query("SELECT * FROM claims WHERE entity_id=? AND property='result'",
                       (entity,))
    assert [r.kind for r in rows] == ["derived"]
    assert rows[0].method == "division_result_from_counts"
    assert json.loads(rows[0].value)["value"] == "rejected"      # 270 ayes, 286 noes


def test_votes_wait_for_a_member_the_file_never_names(store, schema):
    """D35b: the member-voting endpoint gives an id and no name, so it may
    recognise a member but never invent one."""
    result = run(store, schema, "parliament-votes", MEMBER_VOTING)
    assert outcomes(result) == {"deferred"}
    assert all("import them first" in (o.detail or "") for o in result.records)
    assert not store.query("SELECT * FROM entities WHERE type='person'")

    # One question, not four — and filed as an absence, not an ambiguity: there
    # is no second entity to tell this one apart from, so the standing advice
    # about aliases and --rejected-candidates would send a reader hunting for
    # one that does not exist. Found by the slice-8 sweep.
    from analects.core.notes import open_deferred
    parked = open_deferred(store)
    assert len(parked) == 1
    assert parked[0].reason == "missing_entity"
    assert "rejected-candidates" not in parked[0].text


def test_the_same_votes_land_once_the_member_is_there(store, schema):
    run(store, schema, "parliament-votes", MEMBER_VOTING)
    run(store, schema, "parliament-member", MEMBER)
    assert outcomes(run(store, schema, "parliament-votes", MEMBER_VOTING)) == {"created"}


def test_a_whole_division_names_everyone_who_voted(store, schema):
    result = run(store, schema, "parliament-votes", DIVISION)
    assert outcomes(result) == {"created"}
    assert len(result.records) == 84          # the division, one aye, 78 noes, 4 tellers
    assert value(store, schema, "Motion to sit in private", "noes") == 79
    assert decisions(store, schema, "Ruth Jones") == {"aye"}


def test_a_teller_is_not_an_aye(store, schema):
    run(store, schema, "parliament-votes", DIVISION)
    assert decisions(store, schema, "Katrina Murray") == {"teller"}


def test_no_vote_recorded_is_not_a_decision(store, schema):
    """566 members have no vote recorded in this division; none is written."""
    run(store, schema, "parliament-votes", DIVISION)
    people = store.query("SELECT * FROM entities WHERE type='person'")
    assert len(people) == 83


def test_every_voter_cites_their_own_line(store, schema):
    """One event per row of truth (D25a, D35c): the division has its own, and
    so does each member — all pointing at the one division entity."""
    run(store, schema, "parliament-votes", DIVISION)
    assert len(store.query("SELECT * FROM events")) == 84
    assert len(store.query("SELECT * FROM entities WHERE type='vote'")) == 1


def test_the_division_header_is_cut_from_the_document_not_rebuilt(store, schema):
    text = json.dumps(json.loads(DIVISION.read_text()), indent=2, ensure_ascii=False)
    assert _header(text) in text


def test_a_file_that_is_neither_shape_says_so(store, schema, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": "world"}')
    with pytest.raises(ImportFailed, match="neither a member's voting record"):
        run(store, schema, "parliament-votes", bad)


# --------------------------------------------------------- offices and committees


def test_an_office_is_an_entity_held_for_a_period(store, schema):
    run(store, schema, "parliament-member", MEMBER)
    on_that_day = view(store, schema, "Karl Turner", as_of="2023-12-01")
    assert "Shadow Solicitor General" in render_entity(on_that_day, schema)
    assert "Shadow Solicitor General" not in render_entity(
        view(store, schema, "Karl Turner"), schema), "he left it in 2024"


def test_an_office_the_source_does_not_rank_is_left_unranked(store, schema):
    from analects.core.importers.parliament import _rank
    assert _rank("oppositionPosts", "Shadow Minister (Justice)") == "shadow"
    assert _rank("oppositionPosts", "Opposition Whip (Commons)") == "whip"
    assert _rank("governmentPosts", "Solicitor General") is None


# ----------------------------------------------- a name the pack says how to read


def spec(schema):
    return schema.entity("person")


def parts(schema, *names):
    rec = query_record(spec(schema), names[0], {})
    rec.names = list(names)
    rec.values.pop("given_name", None)
    rec.values.pop("surname", None)
    name_parts(spec(schema), rec)
    return rec.values.get("given_name"), rec.values.get("surname")


def test_a_two_word_name_is_split_for_comparison(store, schema):
    assert parts(schema, "Karl Turner") == ({"karl"}, {"turner"})


def test_a_list_form_name_is_never_split(store, schema):
    """D35: a comma is the source saying it used some other order."""
    assert parts(schema, "Turner, Karl") == (None, None)


def test_a_name_that_is_not_two_words_is_never_split(store, schema):
    assert parts(schema, "Lord Cameron of Chipping Norton") == (None, None)
    assert parts(schema, "Iain Duncan Smith") == (None, None)


def test_titles_are_not_part_of_a_name(store, schema):
    assert parts(schema, "Mrs Natalie Elphicke") == ({"natalie"}, {"elphicke"})


def test_a_held_value_beats_a_derived_one(store, schema):
    rec = query_record(spec(schema), "Karl Turner", {"given_name": "Karl"})
    name_parts(spec(schema), rec)
    assert rec.values["given_name"] == {"karl"}
    assert "surname" not in rec.values     # nothing derived once a source has spoken


def test_a_different_given_name_now_vetoes_a_shared_surname(store, schema):
    """The slice-4 gap: a query with only a name could not be ruled out."""
    run(store, schema, "parliament-member", MEMBER)
    result = find(store, schema, "Charlie Turner", "person")
    assert not result.candidates
    assert any("given_name" in why for _, _, why in result.vetoed)
    assert find(store, schema, "Karl Turner", "person").candidates[0].status == "match"


def test_nothing_derived_is_ever_written_down(store, schema):
    """A peer keeps no surname: the split is a comparison, not a claim (D31i)."""
    run(store, schema, "parliament-member",
        GOLDEN / "members-api" / "1467.json")
    entity = resolve_ref(store, schema, "Lord Cameron of Chipping Norton")
    assert not store.query(
        "SELECT * FROM claims WHERE entity_id=? AND property='surname'", (entity,))
