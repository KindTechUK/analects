"""What the first two real research sessions found (D32 … D32f).

None of these was caught by the 265 tests that existed before them. They are
kept together because they share an origin: a deep session on one real site and
a status sweep over a real watchlist, run through the CLI against a graph filled
by a bulk import. Each one is a thing that was wrong, or unreadable, the first
time a person looked at real output.
"""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.brief import _shared_findings, build_brief, build_set_brief, render_set_brief
from analects.core.checks import THIN_SOURCING_SUMMARY_AT
from analects.core.claims import entity_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.read import get_entity, render_entity
from analects.core.resolve import common_values, dupes, entity_record
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge

TODAY = date(2026, 9, 21)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def event(store, schema, quote, published="2026-01-01"):
    ev, _, _ = add_event(store, schema.source_types,
                         url=f"https://s.test/{abs(hash(quote))}",
                         source_type="aggregator", locator="row 1", quote=quote,
                         text=quote, published_at=published)
    return ev.id


def site(store, schema, name, **fields):
    e = event(store, schema, f"{name} exists")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": name, "country": "US", **fields},
                        from_event=e, rejected_candidates="none").id
    merge(store, all_=True)
    return entity


# ------------------------------------------- D32: a value dated forward


def test_a_value_valid_from_the_future_is_not_current(store, schema, cfg):
    """A site whose second building is operational from 2027 is not operational
    today. `expired` had no mirror, so nothing dropped a forward-dated value."""
    entity = site(store, schema, "Not Built Yet")
    e = event(store, schema, "Building 1 operational")
    add_claim(store, schema, entity_id=entity, prop="status", raw="construction",
              from_event=e, valid_from="2026-01-15", valid_to="2027-09-17")
    add_claim(store, schema, entity_id=entity, prop="status", raw="operational",
              from_event=e, valid_from="2027-09-17")
    merge(store, all_=True)

    now = entity_state(store, schema.entity("data_center"), entity, cfg, on=TODAY)
    assert now["status"].current.stored["value"] == "construction"


def test_asked_about_that_future_date_it_is_current_again(store, schema, cfg):
    entity = site(store, schema, "Not Built Yet")
    e = event(store, schema, "Building 1 operational")
    add_claim(store, schema, entity_id=entity, prop="status", raw="construction",
              from_event=e, valid_from="2026-01-15", valid_to="2027-09-17")
    add_claim(store, schema, entity_id=entity, prop="status", raw="operational",
              from_event=e, valid_from="2027-09-17")
    merge(store, all_=True)

    later = entity_state(store, schema.entity("data_center"), entity, cfg,
                         as_of="2027-12-01", on=TODAY)
    assert later["status"].current.stored["value"] == "operational"


def test_a_set_drops_members_that_have_not_started(store, schema, cfg):
    entity = site(store, schema, "Future Tenants")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Later Co", "type": "company"},
                     from_event=event(store, schema, "Later Co exists"),
                     rejected_candidates="none").id
    merge(store, all_=True)
    from analects.core.claims import relation_state
    from analects.core.relations import add_relation
    add_relation(store, schema, subject=entity, edge="tenant", object_=org,
                 from_event=event(store, schema, "Later Co will move in"),
                 valid_from="2028-01-01")
    merge(store, all_=True)
    out, _ = relation_state(store, schema, entity, "data_center", cfg, on=TODAY)
    assert not out.get("tenant", type("x", (), {"values": []})).values


# ------------------------------------- D32c: thin sourcing said once


def test_thin_sourcing_is_summarised_not_repeated(store, schema, cfg):
    entity = site(store, schema, "Thinly Sourced", region="TX", locality="Abilene",
                  status="operational", it_power_mw="100")
    b = build_brief(store, schema, entity, cfg=cfg, on=TODAY)
    thin = [f for f in b.verify if "rest on" in f.text]
    assert len(thin) == 1, [f.text for f in b.verify]
    assert "s.test" in thin[0].text
    assert "name" in thin[0].text and "country" in thin[0].text


def test_a_couple_of_thin_properties_are_still_listed_one_by_one(store, schema, cfg):
    entity = site(store, schema, "Two Fields")
    b = build_brief(store, schema, entity, cfg=cfg, on=TODAY)
    thin = [f for f in b.verify if "best available" in f.text]
    assert 0 < len(thin) < THIN_SOURCING_SUMMARY_AT


def test_a_real_disagreement_comes_before_the_summary(store, schema, cfg):
    """The point of the change: two contested values were hidden behind
    '+8 more' by eleven lines about the site's country."""
    entity = site(store, schema, "Disputed", region="TX", locality="Abilene",
                  status="operational", it_power_mw="100")
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="250",
              from_event=event(store, schema, "the site draws 250 MW", "2026-06-01"))
    merge(store, all_=True)
    b = build_brief(store, schema, entity, cfg=cfg, on=TODAY)
    assert "unverified update" in b.verify[0].text


# --------------------------------- D32d: the set's own findings


CITIES = ["Abilene", "Denton", "Midlothian", "Temple", "Pryor", "Muskogee",
          "Ellendale", "Marble", "Chester", "Dalton", "Goodyear", "Sandston"]


def test_a_finding_every_entity_shares_leaves_the_worklist(store, schema, cfg):
    ids = [site(store, schema, city, region="TX", status="operational")
           for city in CITIES[:5]]
    sb = build_set_brief(store, schema, "sweep", ids, ["status"], cfg=cfg, on=TODAY)
    shared = _shared_findings(sb)
    assert shared, "every site here rests on one aggregator"
    text = render_set_brief(sb)
    assert "true of the whole set:" in text
    assert "nothing here stands out" in text


def test_an_entity_that_differs_is_the_one_ranked(store, schema, cfg):
    ids = [site(store, schema, city, region="TX", it_power_mw="10")
           for city in CITIES[:4]]
    odd = site(store, schema, "Zephyrhills", region="TX", it_power_mw="100")
    add_claim(store, schema, entity_id=odd, prop="it_power_mw", raw="250",
              from_event=event(store, schema, "it draws 250 MW", "2026-06-01"))
    merge(store, all_=True)
    sb = build_set_brief(store, schema, "sweep", ids + [odd], ["it_power_mw"],
                         cfg=cfg, on=TODAY)
    text = render_set_brief(sb)
    assert "1. Zephyrhills" in text
    assert "2. " not in text, text


# ------------------------- D32f: a value most of a type shares


def test_a_value_most_of_a_type_shares_is_not_evidence(store, schema):
    """Seventy US sites: `country=US` agrees for all of them, so two sites of one
    owner in different states were proposed as each other."""
    for n, city in enumerate(CITIES):
        site(store, schema, city, region=f"T{n:02d}")
    records = [entity_record(store, schema, r.id)
               for r in store.query("SELECT id FROM entities WHERE type='data_center'")]
    common = common_values(records, 0.5)
    assert ("country", "us") in common
    assert not any(f == "name" for f, _ in common)


def test_below_ten_entities_commonness_is_not_measured(store, schema):
    for city in CITIES[:3]:
        site(store, schema, city)
    records = [entity_record(store, schema, r.id)
               for r in store.query("SELECT id FROM entities WHERE type='data_center'")]
    assert common_values(records, 0.5) == set()


def test_same_owner_different_place_is_no_longer_a_duplicate(store, schema):
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "CoreWeave", "type": "company"},
                     from_event=event(store, schema, "CoreWeave exists"),
                     rejected_candidates="none").id
    merge(store, all_=True)
    for n, region in enumerate(["TX", "ND", "NC", "VA", "GA", "OK", "IA", "OH",
                                "PA", "MI", "AZ", "NV"]):
        e = event(store, schema, f"CoreWeave site {n} in {region}")
        add_entity(store, schema, type_name="data_center",
                   fields={"name": f"CoreWeave Site {region}", "country": "US",
                           "region": region},
                   edges={"owner": org}, from_event=e, rejected_candidates="none")
        merge(store, all_=True)
    assert not dupes(store, schema, "data_center")


# ----------------------------- D32e: identical forecasts print once


def test_identical_forecasts_print_once(store, schema):
    entity = site(store, schema, "Forecast Twice")
    for when in ("2027-09-17", "2027-11-11", "2028-02-01"):
        add_claim(store, schema, entity_id=entity, prop="status", raw="operational",
                  from_event=event(store, schema, f"operational by {when}"),
                  kind="projection", valid_from=when)
    merge(store, all_=True)
    text = render_entity(get_entity(store, schema, entity, on=TODAY), schema)
    assert text.count("> expected: operational") == 1, text
