"""Slice 3: staleness, the status timeline, notes, the brief, and wide mode."""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.brief import (build_brief, build_set_brief, entity_timeline, parse_where,
                           query, render_brief, render_set_brief, watch_add,
                           watch_members, watch_rm)
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.notes import (ask, close, defer, latest_truth, open_deferred,
                           open_questions, set_truth)
from analects.core.relations import add_relation
from analects.core.sources import add_event
from analects.core.writes import WriteError, add_claim, add_entity, merge, reject

TODAY = date(2026, 9, 18)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def event(store, schema, quote="x", *, url=None, published_at="2026-09-01",
          source_type="primary_filing", text=True):
    url = url or f"https://src.test/{abs(hash((quote, published_at)))}"
    ev, _, _ = add_event(store, schema.source_types, url=url, source_type=source_type,
                         locator="p.1", quote=quote, text=quote if text else None,
                         published_at=published_at)
    return ev.id


def site(store, schema, name="Abilene", edges=None, **fields):
    e = event(store, schema, f"{name} campus")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": name, "country": "US", "region": "TX", **fields},
                        edges=edges or {}, from_event=e, rejected_candidates="none").id
    merge(store, all_=True)
    return entity


def claim(store, schema, entity, prop, value, quote=None, *, published_at="2026-09-01",
          source_type="primary_filing", **kw):
    e = event(store, schema, quote or f"{prop} {value} {published_at}",
              published_at=published_at, source_type=source_type)
    result = add_claim(store, schema, entity_id=entity, prop=prop, raw=value,
                       from_event=e, **kw)
    merge(store, all_=True)
    return result.id


def brief(store, schema, entity, cfg, **kw):
    return build_brief(store, schema, entity, cfg=cfg, on=TODAY, **kw)


# ---------------------------------------------------------------- staleness


def test_max_age_counts_from_the_source_date(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "it_power_mw", "96", published_at="2026-01-01")   # max_age 90
    b = brief(store, schema, s, cfg)
    # D33f: the wording is about the SOURCE's age, not about neglect
    assert any("it_power_mw" in f.text and "days old" in f.text for f in b.stale)


def test_a_fresh_value_is_not_stale(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "it_power_mw", "96", published_at="2026-09-10")
    assert not brief(store, schema, s, cfg).stale


def test_a_passed_projection_is_stale_while_building(store, schema, cfg):
    """projection_passed, with the pack's while_status: [construction, energised]."""
    s = site(store, schema)
    claim(store, schema, s, "status", "construction", published_at="2026-09-01",
          valid_from="2025-01-01")
    claim(store, schema, s, "first_delivery", "2026-H1", kind="projection",
          published_at="2025-06-01")
    b = brief(store, schema, s, cfg)
    assert any("expected 2026-H1" in f.text for f in b.stale)


def test_a_passed_projection_is_not_stale_once_operational(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "status", "operational", published_at="2026-09-01",
          valid_from="2026-07-01")
    claim(store, schema, s, "first_delivery", "2026-H1", kind="projection",
          published_at="2025-06-01")
    assert not any("expected" in f.text for f in brief(store, schema, s, cfg).stale)


def test_status_dwell(store, schema, cfg):
    """datacenter: announced for more than 365 days is stale."""
    s = site(store, schema)
    claim(store, schema, s, "status", "announced", published_at="2026-09-01",
          valid_from="2024-06-01")
    b = brief(store, schema, s, cfg)
    assert any("announced for" in f.text for f in b.stale)


# ----------------------------------------------------------- status timeline


def test_a_forward_skip_is_normal(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "status", "announced", published_at="2025-01-01",
          valid_from="2025-01-01", valid_to="2025-12-31")
    claim(store, schema, s, "status", "operational", published_at="2026-09-01",
          valid_from="2026-01-01")
    assert not any("stepped back" in f.text for f in brief(store, schema, s, cfg).verify)


def test_a_backward_step_needs_verifying(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "status", "operational", published_at="2026-03-01",
          valid_from="2026-03-01")
    claim(store, schema, s, "status", "construction", published_at="2026-09-01",
          valid_from="2026-08-01")
    b = brief(store, schema, s, cfg)
    assert any("stepped back from 'operational' to 'construction'" in f.text
               for f in b.verify)


def test_leaving_a_terminal_status_needs_verifying(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "status", "cancelled", published_at="2026-03-01",
          valid_from="2026-03-01")
    claim(store, schema, s, "status", "construction", published_at="2026-09-01",
          valid_from="2026-08-01")
    assert any("terminal" in f.text for f in brief(store, schema, s, cfg).verify)


# ------------------------------------------------------------------ verify


def test_an_unchecked_quote_needs_verifying(store, schema, cfg):
    s = site(store, schema)
    e = event(store, schema, "reportedly 96 MW", text=False)
    add_claim(store, schema, entity_id=s, prop="it_power_mw", raw="96", from_event=e)
    merge(store, all_=True)
    assert any("never checked" in f.text for f in brief(store, schema, s, cfg).verify)


def test_a_derived_value_with_a_retracted_input_needs_verifying(store, schema, cfg):
    s = site(store, schema)
    base = claim(store, schema, s, "buildings", "8")
    claim(store, schema, s, "it_power_mw", "1200", kind="derived", method="halls",
          inputs=[base])
    assert not any("retracted" in f.text for f in brief(store, schema, s, cfg).verify)
    claim(store, schema, s, "buildings", "8", "the eight-building figure was withdrawn",
          retract=True)
    # a retraction is a NEW claim; the input row never changes, so the check has to
    # look for a later retraction of the input's value
    b = brief(store, schema, s, cfg)
    assert any("derived from buildings=8, which has since been retracted" in f.text
               for f in b.verify)


# ------------------------------------------------------------------- notes


def test_compiled_truth_is_staged_then_shown(store, schema, cfg):
    s = site(store, schema)
    set_truth(store, entity_id=s, text="A campus under construction. Capacity unclear.")
    assert latest_truth(store, s) is None                   # staged, not merged
    merge(store, all_=True)
    assert latest_truth(store, s).text.startswith("A campus")


def test_truth_warns_when_claims_are_newer(store, schema, cfg):
    s = site(store, schema)
    set_truth(store, entity_id=s, text="A campus.")
    merge(store, all_=True)
    claim(store, schema, s, "it_power_mw", "96")
    assert latest_truth(store, s).newer_claims == 1
    assert "merged since this was written" in render_brief(brief(store, schema, s, cfg),
                                                           schema)


def test_deferred_lifecycle(store, schema, cfg):
    s = site(store, schema)
    df = defer(store, text="5 GW portfolio, no sites named", reason="no_site").id
    near = defer(store, text="a second phase?", reason="ambiguous_entity", entity_id=s).id
    merge(store, all_=True)
    assert [d.id for d in open_deferred(store, unattached=True)] == [df]
    assert [d.id for d in brief(store, schema, s, cfg).deferred] == [near]

    close(store, target_id=near, kind="dropped", why="it was phase one")
    merge(store, all_=True)
    assert not brief(store, schema, s, cfg).deferred


def test_resolving_needs_a_target(store, schema):
    df = defer(store, text="x", reason="unsourced").id
    merge(store, all_=True)
    with pytest.raises(WriteError, match="--into"):
        close(store, target_id=df, kind="resolved")


def test_a_bad_reason_is_refused(store, schema):
    with pytest.raises(WriteError, match="no_site"):
        defer(store, text="x", reason="dunno")


def test_questions_are_answered_from_events(store, schema, cfg):
    s = site(store, schema)
    q = ask(store, entity_id=s, text="Is phase 2 the same as the expansion?").id
    merge(store, all_=True)
    assert [x.id for x in open_questions(store, s)] == [q]

    with pytest.raises(WriteError, match="--from"):
        close(store, target_id=q, kind="answered")
    close(store, target_id=q, kind="answered", event_id=event(store, schema, "yes, same"))
    merge(store, all_=True)
    assert not open_questions(store, s)


def test_a_closure_cannot_be_written_twice(store, schema):
    df = defer(store, text="x", reason="unsourced").id
    merge(store, all_=True)
    close(store, target_id=df, kind="dropped", why="duplicate")
    with pytest.raises(WriteError, match="already closed"):
        close(store, target_id=df, kind="dropped", why="again")


def test_rejecting_a_question_takes_its_closure(store, schema):
    s = site(store, schema)
    q = ask(store, entity_id=s, text="why?").id
    c = close(store, target_id=q, kind="dropped", why="moot").id
    reject(store, q)
    assert store.get("closures", c).status == "rejected"


def test_merging_a_closure_pulls_its_question(store, schema):
    s = site(store, schema)
    q = ask(store, entity_id=s, text="why?").id
    c = close(store, target_id=q, kind="dropped", why="moot").id
    merge(store, [c])
    assert store.get("questions", q).status == "merged"


# ------------------------------------------------------------------- brief


def clean_site(store, schema, name="Abilene"):
    """Nothing missing that the pack expects (D48): a status, and someone named
    as responsible for the site."""
    e = event(store, schema, f"Crusoe builds {name}")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": f"Crusoe {name}", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    merge(store, all_=True)
    s = site(store, schema, name, edges={"developer": org})
    claim(store, schema, s, "status", "operational", published_at="2026-09-01")
    return s


def test_a_clean_entity_briefs_in_a_few_lines(store, schema, cfg):
    s = clean_site(store, schema)
    text = render_brief(brief(store, schema, s, cfg), schema)
    assert "nothing needs attention." in text
    # name, status, truth, relations, and nothing else
    assert len(text.splitlines()) <= 5


def test_the_compact_brief_stays_near_its_budget(store, schema, cfg):
    s = site(store, schema)
    for i in range(40):
        ask(store, entity_id=s, text=f"question number {i} about a long and winding matter")
    merge(store, all_=True)
    text = render_brief(brief(store, schema, s, cfg), schema)
    assert len(text) <= 400 * 4 + 120


def test_full_brief_carries_the_timelines(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "status", "construction", published_at="2025-01-01",
          valid_from="2025-01-01", valid_to="2025-12-31")
    claim(store, schema, s, "status", "operational", published_at="2026-09-01",
          valid_from="2026-01-01")
    text = render_brief(brief(store, schema, s, cfg), schema, full=True)
    assert "--- status timeline ---" in text and "construction (2025-01-01)" in text
    assert "--- timeline ---" in text and "status → operational" in text


def test_the_timeline_includes_incoming_relations(store, schema, cfg):
    s = site(store, schema)
    e = event(store, schema, "Crusoe operates it")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    merge(store, all_=True)
    add_relation(store, schema, subject=s, edge="operator", object_=org, from_event=e,
                 valid_from="2025-03-01", valid_to="2026-01-01")
    merge(store, all_=True)
    rows = entity_timeline(store, schema, org)
    assert ("2025-03-01", "← data_center.operator → Abilene") in rows
    assert ("2026-01-01", "← data_center.operator: Abilene ended") in rows


def test_props_narrow_a_brief_to_a_sweep(store, schema, cfg):
    s = site(store, schema)
    claim(store, schema, s, "it_power_mw", "96", published_at="2026-01-01")   # stale
    b = brief(store, schema, s, cfg, props={"status"})
    assert not b.stale


# --------------------------------------------------------------- wide mode


@pytest.mark.parametrize("clause,expected", [
    ("region=TX", ("region", "=", "TX")),
    ("it_power_mw>=100", ("it_power_mw", ">=", "100")),
    ("name~abil", ("name", "~", "abil")),
    ("status in [construction, energised]", ("status", "in", ["construction", "energised"])),
])
def test_where_clauses(clause, expected):
    assert parse_where(clause) == expected


def test_query_filters_on_current_values(store, schema, cfg):
    a = site(store, schema, "Abilene")
    b = site(store, schema, "Midland")
    claim(store, schema, a, "it_power_mw", "1200")
    claim(store, schema, b, "it_power_mw", "96")
    big = query(store, schema, "data_center", ["it_power_mw>=100"], cfg=cfg, on=TODAY)
    assert [v.entity.id for v in big] == [a]
    assert len(query(store, schema, "data_center", ["region=tx"], cfg=cfg, on=TODAY)) == 2


def test_query_can_filter_on_a_relation(store, schema, cfg):
    s = site(store, schema)
    e = event(store, schema, "Crusoe operates it")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    merge(store, all_=True)
    add_relation(store, schema, subject=s, edge="operator", object_=org, from_event=e)
    merge(store, all_=True)
    assert query(store, schema, "data_center", ["operator=Crusoe"], cfg=cfg, on=TODAY)


def test_a_query_on_an_unknown_field_is_refused(store, schema, cfg):
    with pytest.raises(ValueError, match="no property or edge"):
        query(store, schema, "data_center", ["megawatts>1"], cfg=cfg, on=TODAY)


def test_a_query_watchlist_is_re_run(store, schema, cfg):
    site(store, schema, "Abilene")
    watch_add(store, "texas", type_name="data_center", where=["region=TX"])
    assert len(watch_members(store, schema, "texas", cfg=cfg, on=TODAY)[0]) == 1
    site(store, schema, "Midland")                      # added after the watchlist
    assert len(watch_members(store, schema, "texas", cfg=cfg, on=TODAY)[0]) == 2
    assert watch_rm(store, "texas")


def test_the_worklist_ranks_by_attention(store, schema, cfg):
    calm = clean_site(store, schema, "Calm")
    busy = site(store, schema, "Busy")
    claim(store, schema, busy, "it_power_mw", "96", published_at="2026-01-01")    # stale
    claim(store, schema, busy, "status", "operational", published_at="2026-03-01",
          valid_from="2026-03-01")
    claim(store, schema, busy, "status", "construction", published_at="2026-09-01",
          valid_from="2026-08-01")                                               # backward
    sb = build_set_brief(store, schema, "all", [calm, busy], [], cfg=cfg, on=TODAY)
    assert [b.view.entity.id for b in sb.worklist] == [busy]
    text = render_set_brief(sb)
    assert "worklist" in text and "1. Busy" in text


def test_a_same_day_restart_is_continuity(store, schema, cfg):
    """Re-elected for the same seat: not 'ended' then 'started' on one day."""
    e = event(store, schema, "member")
    person = add_entity(store, schema, type_name="person",
                        fields={"name": "A Member", "surname": "Member",
                                "parliament_member_id": "1"},
                        from_event=e, rejected_candidates="none").id
    merge(store, all_=True)
    claim(store, schema, person, "constituency", "Witney", valid_from="2001-06-07",
          valid_to="2010-05-06")
    claim(store, schema, person, "constituency", "Witney", "second term",
          valid_from="2010-05-06", valid_to="2016-09-12")
    whats = [w for _, w in entity_timeline(store, schema, person)]
    assert "constituency: Witney ended" in whats            # the real end, 2016
    assert whats.count("constituency → Witney") == 1   # one start, 2001


def test_since_filters_only_the_timeline(store, schema, cfg):
    """Regression: `since` was shadowed by the status start date inside the brief,
    silently cutting the timeline to when the current status began."""
    s = site(store, schema)
    claim(store, schema, s, "status", "construction", published_at="2025-01-01",
          valid_from="2025-01-01", valid_to="2025-12-31")
    claim(store, schema, s, "status", "operational", published_at="2026-09-01",
          valid_from="2026-01-01")
    everything = brief(store, schema, s, cfg).timeline
    assert everything[0][0] == "2025-01-01"
    recent = brief(store, schema, s, cfg, since="2026-01-01").timeline
    assert recent and all(d >= "2026-01-01" for d, _ in recent)


def test_the_header_carries_external_ids(store, schema, cfg):
    """Regression: a local variable once overwrote the external ids in the brief."""
    s = site(store, schema, epoch_id="ep_9")
    b = brief(store, schema, s, cfg)
    assert b.external_ids == {"epoch_id": "ep_9"}
    assert "epoch_id ep_9" in render_brief(b, schema).splitlines()[0]
