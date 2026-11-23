"""The claims engine: scoring, contested values, and what may become current.

The test that matters most is `test_one_blog_post_cannot_flip_a_status`: recency
alone must not overwrite a well-sourced value, because much current reporting is
AI-generated (D6a).
"""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.claims import entity_state, history
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.read import get_entity, render_entity
from analects.core.sources import add_event
from analects.core.values import agrees, parse_value
from analects.core.writes import add_claim, add_entity, merge

TODAY = date(2026, 3, 20)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


@pytest.fixture
def site(store, schema):
    ev, _, _ = add_event(store, schema.source_types, url="https://crusoe.ai/abilene",
                         source_type="press_release", locator="para 1",
                         quote="the campus is under construction",
                         text="the campus is under construction", published_at="2026-01-05")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Abilene", "country": "US", "region": "TX"},
                        from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True)
    return entity


def claim(store, schema, site, prop, value, *, url, source_type, quote,
          published_at, kind="stated", locator="p.1", **kw):
    ev, _, _ = add_event(store, schema.source_types, url=url, source_type=source_type,
                         locator=locator, quote=quote, text=quote,
                         published_at=published_at)
    result = add_claim(store, schema, entity_id=site, prop=prop, raw=value,
                       from_event=ev.id, kind=kind, **kw)
    merge(store, all_=True)
    return result.id


def state(store, schema, site, cfg, prop, **kw):
    spec = schema.entity("data_center")
    return entity_state(store, spec, site, cfg, on=TODAY, **kw)[prop]


# ------------------------------------------------------- contested and agreement


def test_ninety_six_versus_one_hundred_is_contested(store, schema, site, cfg):
    """D19: equality is exact, so a 4 MW difference is two values, not one."""
    claim(store, schema, site, "it_power_mw", "96", url="https://sec.gov/filing",
          source_type="primary_filing", quote="96 MW of IT load", published_at="2026-02-01")
    claim(store, schema, site, "it_power_mw", "100", url="https://trade.test/abilene",
          source_type="reporting", quote="around 100 MW", published_at="2026-02-10")

    st = state(store, schema, site, cfg, "it_power_mw")
    assert st.is_contested
    assert st.current.stored["value"] == 96          # the filing outranks the trade press
    # newer and weaker, so it is listed as an unverified update rather than
    # silently replacing the filing — but the property is contested either way
    assert st.unverified[0].stored["value"] == 100


def test_a_second_independent_source_corroborates(store, schema, site, cfg):
    claim(store, schema, site, "it_power_mw", "96", url="https://sec.gov/filing",
          source_type="primary_filing", quote="96 MW of IT load", published_at="2026-02-01")
    before = state(store, schema, site, cfg, "it_power_mw").current.score

    claim(store, schema, site, "it_power_mw", "96", url="https://eia.gov/report",
          source_type="official_record", quote="96 MW at the Abilene site",
          published_at="2026-02-05")
    after = state(store, schema, site, cfg, "it_power_mw")
    assert after.current.score > before
    assert after.independent_sources if False else after.current.independent_sources == 2
    assert not after.is_contested


def test_the_same_story_twice_is_one_source(store, schema, site, cfg):
    """Echo detection: an AI rewrite of one story must not count as corroboration."""
    quote = "The Abilene campus is designed for 96 MW of IT load"
    claim(store, schema, site, "it_power_mw", "96", url="https://trade.test/a",
          source_type="reporting", quote=quote, published_at="2026-02-01")
    claim(store, schema, site, "it_power_mw", "96", url="https://aggregator.test/b",
          source_type="reporting", quote="The Abilene campus is designed for 96 MW of IT load.",
          published_at="2026-02-02")
    st = state(store, schema, site, cfg, "it_power_mw")
    assert st.current.independent_sources == 1


# -------------------------------------------------------------- the supersede rule


def test_one_blog_post_cannot_flip_a_status(store, schema, site, cfg):
    """The central rule: recency proposes, confidence disposes (D6a)."""
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="the site remains under construction",
          published_at="2026-01-10", valid_from="2026-01-10")
    claim(store, schema, site, "status", "operational", url="https://aiblog.test/post",
          source_type="reporting", quote="Abilene is now fully operational",
          published_at="2026-03-01", valid_from="2026-03-01")

    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "construction"
    assert st.needs_verifying
    assert st.unverified[0].stored["value"] == "operational"


def test_a_second_source_promotes_the_update(store, schema, site, cfg):
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="the site remains under construction",
          published_at="2026-01-10", valid_from="2026-01-10")
    claim(store, schema, site, "status", "operational", url="https://aiblog.test/post",
          source_type="reporting", quote="Abilene is now fully operational",
          published_at="2026-03-01", valid_from="2026-03-01")
    claim(store, schema, site, "status", "operational", url="https://ercot.test/notice",
          source_type="official_record", quote="load energisation completed at Abilene",
          published_at="2026-03-05", valid_from="2026-03-05")

    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "operational"
    assert not st.unverified


def test_a_strong_single_source_supersedes_on_its_own(store, schema, site, cfg):
    claim(store, schema, site, "status", "construction", url="https://trade.test/x",
          source_type="reporting", quote="still building", published_at="2026-01-10",
          valid_from="2026-01-10")
    claim(store, schema, site, "status", "operational", url="https://sec.gov/8k",
          source_type="primary_filing", quote="commenced commercial operations",
          published_at="2026-03-01", valid_from="2026-03-01")
    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "operational"


# ------------------------------------------------------------------------ kinds


def test_a_rumour_never_becomes_current_on_its_own(store, schema, site, cfg):
    """D7: however often it is repeated."""
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="under construction",
          published_at="2026-01-10")
    for i, domain in enumerate(["a", "b", "c"]):
        claim(store, schema, site, "status", "cancelled", kind="rumoured",
              url=f"https://{domain}.test/leak",
              source_type="reporting", quote=f"people familiar say it is cancelled ({i})",
              published_at="2026-03-01")
    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "construction"
    assert st.rumours and st.rumours[0].stored["value"] == "cancelled"


def test_a_rumour_shows_when_nothing_else_exists(store, schema, site, cfg):
    claim(store, schema, site, "cooling_type", "liquid", kind="rumoured",
          url="https://a.test/leak", source_type="reporting",
          quote="said to use liquid cooling", published_at="2026-03-01")
    st = state(store, schema, site, cfg, "cooling_type")
    assert st.current is None
    assert st.rumours


def test_a_projection_never_contests_a_fact(store, schema, site, cfg):
    claim(store, schema, site, "first_delivery", "2027-H2", kind="projection",
          url="https://crusoe.ai/plan", source_type="press_release",
          quote="expected in H2 2027", published_at="2026-02-01")
    st = state(store, schema, site, cfg, "first_delivery")
    assert st.current is None and st.projections
    assert not st.is_contested


def test_a_derived_claim_is_worth_its_weakest_input(store, schema, site, cfg):
    strong = claim(store, schema, site, "buildings", "8", url="https://sec.gov/filing",
                   source_type="primary_filing", quote="eight buildings",
                   published_at="2026-02-01")
    weak = claim(store, schema, site, "acreage", "900", url="https://blog.test/p",
                 source_type="reporting", quote="about 900 acres",
                 published_at="2026-02-01")
    claim(store, schema, site, "it_power_mw", "1200", kind="derived",
          method="mw_from_buildings", inputs=[strong, weak],
          url="https://analects.local/derivation", source_type="llm_inference",
          quote="8 buildings x 150 MW", published_at="2026-02-02")

    st = state(store, schema, site, cfg, "it_power_mw")
    assert st.current.score < 0.3          # capped by the weak input and llm_inference
    assert "derived" in st.current.kinds


# ------------------------------------------------------------------ retraction


def test_a_retraction_removes_the_value(store, schema, site, cfg):
    claim(store, schema, site, "acreage", "900", url="https://county.test/permit",
          source_type="official_record", quote="900 acres", published_at="2026-02-01")
    assert state(store, schema, site, cfg, "acreage").current is not None

    claim(store, schema, site, "acreage", "900", retract=True,
          url="https://county.test/correction", source_type="official_record",
          quote="the 900 acre figure was withdrawn", published_at="2026-03-01")
    st = state(store, schema, site, cfg, "acreage")
    assert st.current is None
    assert st.retracted


def test_retraction_keeps_the_original_claim_in_history(store, schema, site, cfg):
    claim(store, schema, site, "acreage", "900", url="https://county.test/permit",
          source_type="official_record", quote="900 acres", published_at="2026-02-01")
    claim(store, schema, site, "acreage", "900", retract=True,
          url="https://county.test/correction", source_type="official_record",
          quote="the 900 acre figure was withdrawn", published_at="2026-03-01")
    rows = history(store, site, "acreage", cfg, on=TODAY, schema=schema)
    assert len(rows) == 2 and any(r["retraction"] for r in rows)


# --------------------------------------------------------------- multi and period


def test_multi_properties_hold_a_set_and_are_never_contested(store, schema, site, cfg):
    for alias in ["Stargate Abilene", "Lancium Clean Campus"]:
        claim(store, schema, site, "aliases", alias, url=f"https://a.test/{alias[:4]}",
              source_type="reporting", quote=f"also known as {alias}",
              published_at="2026-02-01")
    st = state(store, schema, site, cfg, "aliases")
    assert len(st.values) == 2
    assert not st.is_contested


def test_periods_do_not_contest_each_other(store, schema, site, cfg):
    claim(store, schema, site, "workforce_construction", "1500",
          url="https://county.test/2025", source_type="official_record",
          quote="1,500 workers in 2025", published_at="2026-01-05", period="2025")
    claim(store, schema, site, "workforce_construction", "2200",
          url="https://county.test/2026", source_type="official_record",
          quote="2,200 workers in 2026", published_at="2026-02-05", period="2026")
    st = state(store, schema, site, cfg, "workforce_construction")
    assert set(st.periods) == {"2025", "2026"}
    assert not st.is_contested


# ---------------------------------------------------------------- two timelines


def test_as_of_asks_what_was_true_then(store, schema, site, cfg):
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="under construction",
          published_at="2026-01-10", valid_from="2026-01-10", valid_to="2026-02-28")
    claim(store, schema, site, "status", "operational", url="https://sec.gov/8k",
          source_type="primary_filing", quote="commenced operations",
          published_at="2026-03-01", valid_from="2026-03-01")

    now = state(store, schema, site, cfg, "status")
    then = state(store, schema, site, cfg, "status", as_of="2026-02-01")
    assert now.current.stored["value"] == "operational"
    assert then.current.stored["value"] == "construction"


def test_known_at_asks_what_we_believed_then(store, schema, site, cfg):
    claim(store, schema, site, "acreage", "900", url="https://county.test/permit",
          source_type="official_record", quote="900 acres", published_at="2026-02-01")
    spec = schema.entity("data_center")
    believed = entity_state(store, spec, site, cfg, known_at="2020-01-01", on=TODAY)
    assert "acreage" not in believed


def test_age_is_staleness_not_disbelief(store, schema, site, cfg):
    """D6e: an old value stays believed but flagged; a weak newer one is surfaced.

    Replaces slice 1's fading test. Fading lowered an old filing's weight so a
    lone trade report could win by default — exactly what D6a exists to stop —
    and made a 2019 official record that someone is an MP read as 2% believed.
    """
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="under construction",
          published_at="2024-01-10", valid_from="2024-01-10")
    claim(store, schema, site, "status", "operational", url="https://trade.test/x",
          source_type="reporting", quote="now operating", published_at="2026-03-01",
          valid_from="2026-03-01")

    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "construction"
    assert st.current.score == pytest.approx(0.9)          # not faded
    assert st.unverified[0].stored["value"] == "operational"

    rows = history(store, site, "status", cfg, on=TODAY, schema=schema)
    filing = next(r for r in rows if r["value"]["value"] == "construction")
    assert filing["weight"] == pytest.approx(0.9)


def test_a_well_supported_update_still_replaces_an_old_value(store, schema, site, cfg):
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="under construction",
          published_at="2024-01-10", valid_from="2024-01-10")
    claim(store, schema, site, "status", "operational", url="https://sec.gov/8k",
          source_type="primary_filing", quote="commenced operations",
          published_at="2026-03-01", valid_from="2026-03-01")
    st = state(store, schema, site, cfg, "status")
    assert st.current.stored["value"] == "operational"
    assert not st.is_contested                  # a transition, not a dispute (D13d)


# ------------------------------------------------------------------- rendering


def test_get_shows_confidence_and_states(store, schema, site, cfg):
    claim(store, schema, site, "status", "construction", url="https://sec.gov/10k",
          source_type="primary_filing", quote="under construction",
          published_at="2026-01-10", valid_from="2026-01-10")
    claim(store, schema, site, "status", "operational", url="https://aiblog.test/post",
          source_type="reporting", quote="now fully operational",
          published_at="2026-03-01", valid_from="2026-03-01")
    view = get_entity(store, schema, site, cfg=cfg, on=TODAY)
    text = render_entity(view, schema, cfg)
    assert "unverified update" in text
    assert "verify: status" in text


def test_a_weakly_sourced_value_never_disappears(store, schema, site, cfg):
    """Found in a live run: when nothing clears the bar, show everything anyway.

    Both values here are weak (a faded filing and a lone trade report). One is
    picked as least-bad and flagged, but the other must still be visible —
    silently dropping a value an analyst has seen in the wild is worse than
    showing a weak one.
    """
    claim(store, schema, site, "status", "construction", url="https://trade.test/a",
          source_type="reporting", quote="still building", published_at="2025-01-10",
          valid_from="2025-01-10")
    claim(store, schema, site, "status", "operational", url="https://blog.test/b",
          source_type="reporting", quote="now open", published_at="2025-06-01",
          valid_from="2025-06-01")

    st = state(store, schema, site, cfg, "status")
    assert st.current_is_unverified
    shown = {st.current.stored["value"]} | {v.stored["value"] for v in st.unverified}
    assert shown == {"construction", "operational"}


def test_an_undated_claim_is_not_evidence_about_the_past(store, schema, site, cfg):
    """D18: an undated claim counts as valid from when it was recorded.

    A January 2026 filing saying "Crusoe operates the site" says nothing about
    June 2025, so an as-of query for 2025 must not answer with it.
    """
    claim(store, schema, site, "cooling_type", "liquid", url="https://sec.gov/10k",
          source_type="primary_filing", quote="liquid cooled", published_at="2026-01-10")

    now = state(store, schema, site, cfg, "cooling_type")
    assert now.current.stored["value"] == "liquid"

    spec = schema.entity("data_center")
    earlier = entity_state(store, spec, site, cfg, as_of="2025-06-01", on=TODAY)
    assert "cooling_type" not in earlier
