"""Slice 11: what was said in Parliament, and what is not a statement.

Against captured real Hansard responses: a topic search that returns nineteen
members, and a member search that returns six contributions every one of which
was made from the Chair.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analects.core.brief import query
from analects.core.importers import ImportFailed, run_import
from analects.core.importers.hansard import from_the_chair
from analects.core.read import get_entity, render_entity
from analects.core.values import LABEL_WIDTH, as_label
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
TOPIC = GOLDEN / "hansard" / "data-centres-spoken.json"
CHAIR = GOLDEN / "hansard" / "4030-spoken.json"
SHANKS = GOLDEN / "members-api" / "4998.json"
PUBLISHED = "2026-09-22"


def run(store, schema, path=TOPIC, **kw):
    kw.setdefault("published_at", PUBLISHED)
    return run_import(store, schema, "hansard", str(path), **kw)


def view(store, schema, entity, **kw):
    return get_entity(store, schema, resolve_ref(store, schema, entity), **kw)


def outcomes(result):
    return {o.outcome for o in result.records}


# --------------------------------------------------------- what was recorded


def test_a_contribution_becomes_a_statement(store, schema):
    result = run(store, schema)
    assert outcomes(result) == {"created"}
    statements = query(store, schema, "statement", [])
    assert len(statements) == 19
    people = query(store, schema, "person", [])
    assert len(people) == 17


def test_a_statement_is_attributed_to_the_member_who_made_it(store, schema):
    run(store, schema)
    # `made` is declared `inverse_of: statement.made_by`, so the canonical
    # relation hangs off the statement and the person reads it back.
    shanks = view(store, schema, "Michael Shanks")
    assert "made" in shanks.in_edges


def test_the_debate_is_the_topic_and_the_search_term_is_not(store, schema):
    """We searched for "data centres"; Hansard called the debate something else,
    and what the graph stores is what the record says."""
    run(store, schema)
    topics = set()
    for v in query(store, schema, "statement", []):
        state = get_entity(store, schema, v.entity.id).state.get("topic")
        topics |= {x.stored["value"] for x in state.values} if state else set()
    assert "National Energy System Operator: Blackout Risk" in \
        {t for t in topics if t.startswith("National Energy")} or any(
            t.startswith("National Energy System Operator") for t in topics)
    assert not any("data centres" == t.lower() for t in topics)


def test_a_repeated_contribution_is_filed_once(store, schema):
    """The API returns twenty results and repeats one of them."""
    body = json.loads(TOPIC.read_text())
    assert len(body["Results"]) == 20
    assert len({r["ContributionExtId"] for r in body["Results"]}) == 19
    assert len(run(store, schema).records) == 19


def test_importing_the_same_search_twice_changes_nothing(store, schema):
    run(store, schema)
    assert outcomes(run(store, schema)) == {"unchanged"}


def test_a_file_that_is_not_a_hansard_response_says_so(store, schema):
    with pytest.raises(ImportFailed, match="not a Hansard contributions"):
        run(store, schema, SHANKS)


# ------------------------------------------------- what is not a statement


def test_keeping_order_is_not_a_view(store, schema):
    """D38: Hansard attributes every utterance, including from the Chair."""
    result = run(store, schema, CHAIR)
    assert outcomes(result) == {"skipped"}
    assert len(result.records) == 6
    assert all("in the Chair" in (r.detail or "") for r in result.records)
    assert not store.query("SELECT * FROM entities WHERE type='statement'")


def test_the_marker_is_the_sources_own(store, schema):
    assert from_the_chair({"AttributedTo": "Karl Turner (in the Chair)"})
    assert not from_the_chair(
        {"AttributedTo": "Chris Hinchliff (North East Hertfordshire) (Lab)"})


def test_a_skip_is_reported_rather_than_silent(store, schema):
    """A source that holds rows we will not store must say so, or a reader
    cannot tell a filter from an empty result."""
    result = run(store, schema, CHAIR)
    assert result.counts() == {"skipped": 6}


# ------------------------------------------------------------- the join


def test_hansard_and_the_members_api_are_one_person(store, schema):
    run(store, schema)
    before = len(query(store, schema, "person", []))
    run_import(store, schema, "parliament-member", str(SHANKS),
               published_at=PUBLISHED)
    assert len(query(store, schema, "person", [])) == before, "no second Shanks"
    shanks = view(store, schema, "Michael Shanks")
    assert shanks.state["parliament_member_id"].current.independent_sources >= 2
    assert "holds" in shanks.out_edges and "made" in shanks.in_edges


# ------------------------------------------------- a speech is not a label


def test_a_long_name_is_cut_when_it_labels_somebody_elses_line(store, schema):
    """D38b: a minister's answer runs to fifteen hundred characters, and
    printed in full it buried every other relation on the page."""
    run(store, schema)
    run_import(store, schema, "parliament-member", str(SHANKS),
               published_at=PUBLISHED)
    text = render_entity(view(store, schema, "Michael Shanks"), schema)
    made = [line for line in text.splitlines() if "made" in line]
    assert made and all(len(line) < 200 for line in made), made
    assert "…" in made[0]


def test_the_statement_itself_keeps_every_word(store, schema):
    run(store, schema)
    for v in query(store, schema, "statement", []):
        state = get_entity(store, schema, v.entity.id).state["quote"]
        if state.current.stored["value"].startswith("The hon. Gentleman asks"):
            assert len(state.current.stored["value"]) > LABEL_WIDTH * 5
            return
    raise AssertionError("the minister's answer is not in the graph")


def test_as_label_folds_whitespace_and_marks_the_cut(store, schema):
    assert as_label("a b") == "a b"
    assert as_label("a\n\nb") == "a b"
    long = "x" * (LABEL_WIDTH + 50)
    assert len(as_label(long)) == LABEL_WIDTH + 1 and as_label(long).endswith("…")
