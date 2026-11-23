"""Time you can resume from (D52).

An agent that comes back to a graph reads its brief as the state of the world. So
a stage that simply followed another must read as history, not a dispute; a
value that stopped must read as stopped, not withdrawn; and a partial date must
mean the whole span it names.
"""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.brief import entity_timeline
from analects.core.claims import entity_state, history, relation_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.notes import latest_truth, set_truth
from analects.core.ops import run_ops
from analects.core.read import get_entity, render_entity, render_history
from analects.core.relations import add_relation
from analects.core.sources import add_event
from analects.core.values import end_bound, start_bound
from analects.core.writes import WriteError, add_claim, add_entity, merge

TODAY = date(2026, 9, 20)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def event(store, schema, url, quote, published_at, source_type="reporting"):
    ev, _, _ = add_event(store, schema.source_types, url=url, source_type=source_type,
                         locator="para 1", quote=quote, text=quote,
                         published_at=published_at)
    return ev.id


def entity(store, schema, type_name, name, **fields):
    ev = event(store, schema, f"https://example.test/{name.replace(' ', '-')}",
               f"{name} exists", "2025-01-01", "official_record")
    out = add_entity(store, schema, type_name=type_name,
                     fields={"name": name, **fields}, from_event=ev,
                     rejected_candidates="none").id
    merge(store, all_=True)
    return out


def status(store, schema, site, cfg, **kw):
    spec = schema.entity("data_center")
    return entity_state(store, spec, site, cfg, on=TODAY, **kw)["status"]


# ------------------------------------------------------------ partial dates


def test_a_partial_date_means_the_span_it_names():
    assert start_bound("2026") == "2026-01-01" and end_bound("2026") == "2026-12-31"
    assert end_bound("2026-02") == "2026-02-28"
    assert start_bound("2026-Q3") == "2026-07-01"
    assert start_bound("2026-06-12T15:14:48.673") == "2026-06-12"
    assert start_bound("not a date") == "not a date"


def test_a_value_valid_to_a_year_holds_through_that_year(store, schema, cfg):
    site = entity(store, schema, "data_center", "Alder Campus", country="US", region="TX")
    ev = event(store, schema, "https://county.test/permit", "permitted through 2026",
               "2026-01-10", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="permitted",
              from_event=ev, valid_from="2026-01-10", valid_to="2026")
    merge(store, all_=True)
    # compared as text, "2026" < "2026-09-20" and the permit had already lapsed
    assert status(store, schema, site, cfg).current.stored["value"] == "permitted"


# ------------------------------------------- a source telling a sequence (D13d)


def test_a_source_restating_the_earlier_stage_is_history_not_a_dispute(store, schema, cfg):
    """The shape of a real case: the article reporting construction also says the
    project was announced, without a date. It is one source telling a story."""
    site = entity(store, schema, "data_center", "Birch Project", country="US", region="TX")
    first = event(store, schema, "https://news.test/announce", "Birch was announced",
                  "2025-07-24", "press_release")
    add_claim(store, schema, entity_id=site, prop="status", raw="announced",
              from_event=first, valid_from="2025-07-24")
    later = event(store, schema, "https://news.test/update",
                  "Birch, announced last July, is now under construction",
                  "2026-06-12", "press_release")
    add_claim(store, schema, entity_id=site, prop="status", raw="announced",
              from_event=later)
    add_claim(store, schema, entity_id=site, prop="status", raw="construction",
              from_event=later, valid_from="2026")
    merge(store, all_=True)

    st = status(store, schema, site, cfg)
    assert st.current.stored["value"] == "construction"
    assert not st.contested


def test_the_same_stage_restated_later_by_another_source_still_contests(store, schema, cfg):
    """A different source saying "still only announced" after construction began is
    a real disagreement, and stays one."""
    site = entity(store, schema, "data_center", "Cedar Project", country="US", region="TX")
    a = event(store, schema, "https://county.test/cedar", "construction began in March",
              "2026-03-20", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="construction",
              from_event=a, valid_from="2026-03")
    b = event(store, schema, "https://other.test/cedar", "Cedar remains at the announced stage",
              "2026-05-01", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="announced", from_event=b)
    merge(store, all_=True)
    st = status(store, schema, site, cfg)
    assert st.is_contested


def test_a_cancellation_after_a_rumour_is_history(store, schema, cfg):
    site = entity(store, schema, "data_center", "Dogwood Project", country="US", region="TX")
    rumour = event(store, schema, "https://paper.test/dogwood", "plans for Dogwood emerged",
                   "2026-07-12", "reporting")
    add_claim(store, schema, entity_id=site, prop="status", raw="rumoured",
              from_event=rumour, valid_from="2026-07")
    end = event(store, schema, "https://paper.test/dogwood-off",
                "the rumoured Dogwood project was cancelled in August", "2026-08-17",
                "reporting")
    add_claim(store, schema, entity_id=site, prop="status", raw="rumoured", from_event=end)
    add_claim(store, schema, entity_id=site, prop="status", raw="cancelled",
              from_event=end, valid_from="2026-08")
    second = event(store, schema, "https://wire.test/dogwood", "Dogwood has been cancelled",
                   "2026-08-18", "reporting")
    add_claim(store, schema, entity_id=site, prop="status", raw="cancelled",
              from_event=second, valid_from="2026-08")
    merge(store, all_=True)
    st = status(store, schema, site, cfg)
    assert st.current.stored["value"] == "cancelled"
    assert not st.is_contested


# ----------------------------------------------------------------- endings


@pytest.fixture
def left(store, schema):
    """A developer that left a project at some point before a June report."""
    site = entity(store, schema, "data_center", "Elm Project", country="US", region="TX")
    org = entity(store, schema, "organisation", "Fir Builders")
    joined = event(store, schema, "https://news.test/elm", "Fir Builders is developing Elm",
                   "2025-07-24", "press_release")
    add_relation(store, schema, subject=site, edge="developer", object_=org,
                 from_event=joined, valid_from="2025-07-24")
    report = event(store, schema, "https://news.test/elm-june",
                   "Fir Builders left the Elm project months ago", "2026-06-12")
    rel = add_relation(store, schema, subject=site, edge="developer", object_=org,
                       from_event=report, ended_by="2026-06")
    merge(store, all_=True)
    return site, org, rel.id


def developers(store, schema, site, cfg, as_of=None):
    out, _ = relation_state(store, schema, site, "data_center", cfg, on=TODAY, as_of=as_of)
    st = out.get("developer")
    return st.current if st else None


def test_an_ending_stops_the_value_without_withdrawing_it(store, schema, cfg, left):
    site, org, _ = left
    assert developers(store, schema, site, cfg) is None
    # before the bound it held, and a read then says it may have stopped
    held = developers(store, schema, site, cfg, as_of="2026-01-15")
    assert held is not None and held.ended == ("2026-06", "by")
    text = render_entity(get_entity(store, schema, site, cfg=cfg, as_of="2026-01-15", on=TODAY),
                         schema, cfg)
    assert "may have ended by 2026-06" in text
    # after the bound it had ended, whenever the ending was recorded
    assert developers(store, schema, site, cfg, as_of="2026-07-01") is None


def test_an_ending_is_on_the_record(store, schema, cfg, left):
    site, _, rel = left
    assert any(when == "2026-06" and what.startswith(
                   "developer: Fir Builders ended (by then at the latest)")
               for when, what in entity_timeline(store, schema, site))
    rows = history(store, site, "developer", cfg, on=TODAY, schema=schema)
    assert "[ended by 2026-06]" in render_history(rows).replace("  [", " [")


def test_an_ending_is_not_a_retraction(store, schema, cfg):
    site = entity(store, schema, "data_center", "Gum Campus", country="US", region="TX")
    ev = event(store, schema, "https://news.test/gum", "Gum is operational", "2026-01-01")
    with pytest.raises(WriteError, match="one or the other"):
        add_claim(store, schema, entity_id=site, prop="status", raw="operational",
                  from_event=ev, retract=True, ended_on="2026-02-01")
    with pytest.raises(WriteError, match="not both"):
        add_claim(store, schema, entity_id=site, prop="status", raw="operational",
                  from_event=ev, ended_on="2026-02-01", ended_by="2026-03")
    with pytest.raises(WriteError, match="own date"):
        add_claim(store, schema, entity_id=site, prop="status", raw="operational",
                  from_event=ev, valid_to="2026-02-01", ended_on="2026-02-01")
    with pytest.raises(WriteError, match="static"):
        add_claim(store, schema, entity_id=site, prop="name", raw="Gum",
                  from_event=ev, ended_on="2026-02-01")
    with pytest.raises(WriteError, match="not a date"):
        add_claim(store, schema, entity_id=site, prop="status", raw="operational",
                  from_event=ev, ended_by="soon")


def test_an_exact_ending_closes_the_value_on_its_day(store, schema, cfg):
    site = entity(store, schema, "data_center", "Hazel Campus", country="US", region="TX")
    ev = event(store, schema, "https://news.test/hazel", "Hazel paused on 3 June",
               "2026-06-10", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="construction",
              from_event=ev, valid_from="2025-01")
    add_claim(store, schema, entity_id=site, prop="status", raw="construction",
              from_event=ev, ended_on="2026-06-03")
    merge(store, all_=True)
    assert status(store, schema, site, cfg).current is None
    assert status(store, schema, site, cfg, as_of="2026-06-01").current.stored["value"] \
        == "construction"


def test_an_ending_travels_as_an_op(store, schema, cfg):
    site = entity(store, schema, "data_center", "Ivy Campus", country="US", region="TX")
    org = entity(store, schema, "organisation", "Juniper Power")
    ev = event(store, schema, "https://news.test/ivy", "Juniper operated Ivy until May",
               "2026-06-01", "official_record")
    run_ops(store, schema, [
        {"op": "relation", "subject": site, "edge": "operator", "object": org,
         "from": ev, "valid_from": "2024-01"},
        {"op": "relation", "subject": site, "edge": "operator", "object": org,
         "from": ev, "ended_on": "2026-05-31"}])
    merge(store, all_=True)
    rows = store.query("SELECT ended, valid_to FROM claims WHERE property='operator'")
    assert {(r.ended, r.valid_to) for r in rows} == {(None, None), ("on", "2026-05-31")}


# ------------------------------------------------------------ truth, same batch


def test_a_truth_written_with_its_claims_is_not_out_of_date(store, schema, cfg):
    site = entity(store, schema, "data_center", "Kauri Campus", country="US", region="TX")
    ev = event(store, schema, "https://news.test/kauri", "Kauri is 96 MW", "2026-02-01")
    add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="96", from_event=ev)
    set_truth(store, entity_id=site, text="A 96 MW campus.")
    # merged truth first, the claim after it: the order a by-id merge can take
    truth = store.query("SELECT id FROM truths")[0].id
    merge(store, ids=[truth])
    merge(store, all_=True)
    assert latest_truth(store, site).newer_claims == 0


def test_a_recounted_stage_is_not_a_step_back(store, schema, cfg):
    """The timeline reads the story the same way: an announcement a filing recounts
    does not make the status step back from construction."""
    from analects.core.checks import status_timeline, status_timeline_findings
    site = entity(store, schema, "data_center", "Linden Campus", country="US", region="TX")
    spec = schema.entity("data_center")
    first = event(store, schema, "https://county.test/linden-a", "Linden was announced",
                  "2025-07-24", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="announced",
              from_event=first, valid_from="2025-07-24")
    later = event(store, schema, "https://county.test/linden-b",
                  "Linden, announced last July, has been under construction since March",
                  "2026-06-12", "official_record")
    add_claim(store, schema, entity_id=site, prop="status", raw="announced", from_event=later)
    add_claim(store, schema, entity_id=site, prop="status", raw="construction",
              from_event=later, valid_from="2026-03")
    merge(store, all_=True)
    assert [v for _, v in status_timeline(store, spec, site)] == ["announced", "construction"]
    assert not status_timeline_findings(store, spec, site)
