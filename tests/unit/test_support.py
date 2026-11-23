"""Slice 26: does a claim's own quote say its value? (D49b). Invented names (D29b)."""

from __future__ import annotations

import pytest

from analects.core.sources import add_event
from analects.core.support import checker_verdict, rule_support, support_of
from analects.core.store import utcnow
from analects.core.writes import add_claim, add_entity, merge

TEXT = ("Alder Campus is planned at 1.2 GW. Kilbrae broke ground on the Alder campus on "
        "2 September 2025. The Alder campus will draw 1,500 MW. The project cost $2.5bn. "
        "The site in Loma County was approved in March 2025. Alder reached a milestone. "
        "Alder is fully operational. Kilbrae Compute runs Alder. It opened in 2024 and grew in 2025.")


@pytest.fixture
def alder(store, schema):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/a",
                        source_type="press_release", locator="p.1",
                        quote="Alder Campus is planned at 1.2 GW.", text=TEXT,
                        published_at="2026-09-01")
    s = add_entity(store, schema, type_name="data_center",
                   fields={"name": "Alder Campus", "country": "US", "region": "TX"},
                   from_event=e.id, rejected_candidates="none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return s


def claim(store, schema, entity, prop, value, quote, **kw):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/b",
                        source_type="press_release", locator="p.2", quote=quote, text=TEXT,
                        published_at="2026-09-02")
    c = add_claim(store, schema, entity_id=entity, prop=prop, raw=value, from_event=e.id, **kw)
    return store.get("claims", c.id)


def verdict(store, schema, c):
    return rule_support(store, schema, c).verdict


def test_a_figure_in_another_unit_is_the_same_figure(store, schema, alder):
    c = claim(store, schema, alder, "it_power_mw", "1200", "Alder Campus is planned at 1.2 GW.")
    assert verdict(store, schema, c) == "supported"


def test_a_different_figure_in_the_unit_is_not_supported(store, schema, alder):
    c = claim(store, schema, alder, "it_power_mw", "1200",
              "The Alder campus will draw 1,500 MW.")
    s = rule_support(store, schema, c)
    assert s.verdict == "not_supported" and "1500 MW" in s.why


def test_no_figure_is_unclear(store, schema, alder):
    c = claim(store, schema, alder, "it_power_mw", "1200", "Alder reached a milestone.")
    assert verdict(store, schema, c) == "unclear"


def test_money_keeps_its_currency(store, schema, alder):
    c = claim(store, schema, alder, "capex", "$2.5bn", "The project cost $2.5bn.")
    assert verdict(store, schema, c) == "supported"
    c = claim(store, schema, alder, "capex", "EUR 2.5bn", "The project cost $2.5bn.")
    assert verdict(store, schema, c) == "unclear"
    c = claim(store, schema, alder, "capex", "$3bn", "The project cost $2.5bn.")
    assert verdict(store, schema, c) == "not_supported"


def test_a_status_needs_the_words_and_the_date(store, schema, alder):
    quote = "Kilbrae broke ground on the Alder campus on 2 September 2025."
    dated = claim(store, schema, alder, "status", "construction", quote,
                  valid_from="2025-09-02")
    assert verdict(store, schema, dated) == "supported"
    undated = claim(store, schema, alder, "status", "construction", quote)
    s = rule_support(store, schema, undated)
    assert s.verdict == "unclear" and "not when" in s.why
    wrong_day = claim(store, schema, alder, "status", "construction", quote,
                      valid_from="2025-10-01")
    assert verdict(store, schema, wrong_day) == "not_supported"


def test_an_official_page_read_today_is_dated_by_the_reading(store, schema, alder):
    """A council page shows a count as it stands and never the day it was read (D49g)."""
    today = utcnow()[:10]
    page = "Buildings on site: 4"

    def read(source_type, prop, value, when):
        e, _, _ = add_event(store, schema.source_types, url=f"https://k.example/{source_type}",
                            source_type=source_type, locator="summary", quote=page, text=page)
        c = add_claim(store, schema, entity_id=alder, prop=prop, raw=value, from_event=e.id,
                      valid_from=when)
        return rule_support(store, schema, store.get("claims", c.id))

    s = read("official_record", "buildings", "4", today)
    assert s.verdict == "supported" and f"as read on {today}" in s.why
    assert read("official_record", "buildings", "4", "2025-01-02").verdict == "unclear"
    assert read("press_release", "buildings", "4", today).verdict == "unclear"
    assert read("official_record", "buildings", "5", today).verdict != "supported"


def test_a_status_read_today_still_needs_its_date(store, schema, alder):
    today = utcnow()[:10]
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/register",
                        source_type="official_record", locator="summary",
                        quote="Alder is fully operational.", text=TEXT)
    c = add_claim(store, schema, entity_id=alder, prop="status", raw="operational",
                  from_event=e.id, valid_from=today)
    assert rule_support(store, schema, store.get("claims", c.id)).verdict == "unclear"


def test_another_stage_in_the_quote_is_not_supported(store, schema, alder):
    c = claim(store, schema, alder, "status", "construction", "Alder is fully operational.",
              valid_from="2026-01-01")
    s = rule_support(store, schema, c)
    assert s.verdict == "not_supported" and "operational" in s.why


def test_a_month_date_is_read_at_its_precision(store, schema, alder):
    quote = "The site in Loma County was approved in March 2025."
    c = claim(store, schema, alder, "status", "permitted", quote, valid_from="2025-03")
    assert verdict(store, schema, c) == "supported"


def test_several_dates_none_this_one_is_unclear(store, schema, alder):
    quote = "It opened in 2024 and grew in 2025."
    c = claim(store, schema, alder, "status", "operational", quote, valid_from="2023")
    assert verdict(store, schema, c) == "unclear"


def test_a_string_is_found_or_unclear(store, schema, alder):
    assert verdict(store, schema, claim(
        store, schema, alder, "county", "Loma County",
        "The site in Loma County was approved in March 2025.")) == "supported"
    assert verdict(store, schema, claim(
        store, schema, alder, "county", "Pecos County",
        "The site in Loma County was approved in March 2025.")) == "unclear"


def test_a_withdrawal_is_for_a_person(store, schema, alder):
    c = claim(store, schema, alder, "it_power_mw", "1200", "Alder Campus is planned at 1.2 GW.",
              retract=True)
    assert verdict(store, schema, c) == "unclear"


def test_a_checker_verdict_sits_beside_the_rule(store, schema, alder):
    c = claim(store, schema, alder, "it_power_mw", "1200", "Alder reached a milestone.")
    assert checker_verdict(store, c.id) is None
    from analects.core.refresh import support_record
    support_record(store, schema, {"researcher": "minicheck", "judgements": [
        {"target": c.id, "verdict": "not_supported", "why": "a milestone is not a figure"}]})
    s = support_of(store, schema, c)
    assert s["rule"]["verdict"] == "unclear"
    assert s["checker"]["verdict"] == "not_supported" and s["checker"]["by"] == "tester/minicheck"
    assert s["verdict"] == "not_supported"
