"""Slice 4: the resolver in use — find, duplicates, merges, and not-same (D11, D20, D21)."""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.brief import build_brief
from analects.core.claims import entity_state, relation_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.identity import canonical, members, merge_entities, not_same, unmerge
from analects.core.read import get_entity
from analects.core.relations import add_relation
from analects.core.resolve import dupes, find
from analects.core.sources import add_event
from analects.core.writes import WriteError, add_claim, add_entity, merge, resolve_ref

TODAY = date(2026, 9, 18)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def event(store, schema, quote="x"):
    ev, _, _ = add_event(store, schema.source_types, url=f"https://s.test/{abs(hash(quote))}",
                         source_type="primary_filing", locator="p.1", quote=quote,
                         text=quote, published_at="2026-09-01")
    return ev.id


def site(store, schema, name, reject=None, **fields):
    e = event(store, schema, f"{name} {fields}")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": name, "country": "US", "region": "TX", **fields},
                        from_event=e, rejected_candidates=reject or "none").id
    merge(store, all_=True)
    return entity


@pytest.fixture
def planted(store, schema):
    """A duplicate planted on purpose: the same Epoch id under two names."""
    a = site(store, schema, "Abilene", epoch_id="ep_77")
    b = site(store, schema, "Crusoe Abilene Campus", reject=a, epoch_id="ep_77")
    claim_ev = event(store, schema, "1.2 GW")
    add_claim(store, schema, entity_id=b, prop="it_power_mw", raw="1200", from_event=claim_ev)
    merge(store, all_=True)
    return a, b


# --------------------------------------------------------------------- find


def test_find_by_external_id(store, schema, planted):
    result = find(store, schema, "ep_77", "data_center")
    assert result.verdict == "ambiguous"        # two entities hold one id: a duplicate
    assert {c.entity_id for c in result.candidates} == set(planted)


def test_find_surfaces_a_deferred_item(store, schema):
    from analects.core.notes import defer
    defer(store, text="Midland expansion of 500 MW, no site named", reason="no_site")
    merge(store, all_=True)
    result = find(store, schema, "Midland expansion", "data_center")
    assert result.deferred and "Midland" in result.deferred[0]["text"]


# -------------------------------------------------------------------- dupes


def test_dupes_finds_the_planted_duplicate(store, schema, planted):
    a, b = planted
    pairs = dupes(store, schema, "data_center")
    assert [(p.a, p.b, p.layer) for p in pairs] == [(b, a, "external_id")]


def test_the_brief_flags_a_shared_id(store, schema, planted, cfg):
    a, _ = planted
    b = build_brief(store, schema, a, cfg=cfg, on=TODAY)
    assert any("epoch_id ep_77 is also held by" in f.text for f in b.verify)


# -------------------------------------------------------------------- merge


def test_a_merge_waits_for_a_human(store, schema, planted):
    """Hard rule 4: `merge --all` leaves an entity merge staged (D20b)."""
    a, b = planted
    decision = merge_entities(store, merged_away=b, kept=a, from_event=None,
                              why="same Epoch id").id
    counts = merge(store, all_=True)
    assert counts.get("held for confirmation") == 1
    assert store.get("decisions", decision).status == "staged"
    merge(store, [decision])                       # merged by id: a human decided
    assert store.get("decisions", decision).status == "merged"


def test_after_a_merge_reads_follow(store, schema, planted, cfg):
    a, b = planted
    merge(store, [merge_entities(store, merged_away=b, kept=a, from_event=None,
                                 why="same Epoch id").id])
    assert canonical(store, b) == a and members(store, a) == [a, b]
    state = entity_state(store, schema.entity("data_center"), a, cfg, on=TODAY)
    assert state["it_power_mw"].current.stored["value"] == 1200     # b's claim, read on a
    assert resolve_ref(store, schema, "Crusoe Abilene Campus") == a
    assert not dupes(store, schema, "data_center")
    assert not find(store, schema, "Abilene", "data_center").candidates[0].entity_id == b


def test_relations_follow_a_merge(store, schema, planted, cfg):
    a, b = planted
    e = event(store, schema, "Crusoe operates it")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    merge(store, all_=True)
    add_relation(store, schema, subject=b, edge="operator", object_=org, from_event=e)
    merge(store, all_=True)
    merge(store, [merge_entities(store, merged_away=b, kept=a, from_event=None,
                                 why="same id").id])
    out, _ = relation_state(store, schema, a, "data_center", cfg, on=TODAY)
    assert out["operator"].current.stored["label"] == "Crusoe"
    _, incoming = relation_state(store, schema, org, "organisation", cfg, on=TODAY)
    assert [v.stored["value"] for v in incoming["← data_center.operator"].values] == [a]


def test_unmerge(store, schema, planted):
    a, b = planted
    decision = merge_entities(store, merged_away=b, kept=a, from_event=None, why="x").id
    merge(store, [decision])
    undo = unmerge(store, same_as_id=decision, why="different phases after all").id
    assert merge(store, all_=True).get("held for confirmation") == 1   # waits too
    merge(store, [undo])
    assert canonical(store, b) == b and members(store, a) == [a]


def test_a_merge_needs_a_reason(store, schema, planted):
    a, b = planted
    with pytest.raises(WriteError, match="why"):
        merge_entities(store, merged_away=b, kept=a, from_event=None)


def test_types_must_match(store, schema, planted):
    a, _ = planted
    e = event(store, schema, "org")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    with pytest.raises(WriteError, match="cannot merge"):
        merge_entities(store, merged_away=org, kept=a, from_event=None, why="x")


# ----------------------------------------------------------------- not-same


def test_not_same_suppresses_a_false_pair(store, schema):
    """QTS DC1 and QTS ATL2: proposed by context, but they are different halls."""
    e = event(store, schema, "QTS operates both")
    qts = add_entity(store, schema, type_name="organisation",
                     fields={"name": "QTS", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    merge(store, all_=True)
    one = add_entity(store, schema, type_name="data_center",
                     fields={"name": "QTS Atlanta DC1", "country": "US", "region": "GA",
                             "locality": "Atlanta"},
                     edges={"operator": qts}, from_event=e, rejected_candidates="none").id
    merge(store, all_=True)
    with pytest.raises(WriteError, match="hard rule 5"):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": "QTS Atlanta ATL2", "country": "US", "region": "GA",
                           "locality": "Atlanta"},
                   edges={"operator": qts}, from_event=e, rejected_candidates="none")
    two = add_entity(store, schema, type_name="data_center",
                     fields={"name": "QTS Atlanta ATL2", "country": "US", "region": "GA",
                             "locality": "Atlanta"},
                     edges={"operator": qts}, from_event=e, rejected_candidates=one).id
    merge(store, all_=True)
    # naming it at creation was the decision: it is kept, and not asked again (D53)
    assert not dupes(store, schema, "data_center")
    decision = store.query("SELECT * FROM decisions WHERE kind='different_from'")[0]
    assert {decision.a_id, decision.b_id} == {one, two}
    assert "rejected-candidates" in decision.why
    # recording it again by hand changes nothing
    not_same(store, a=two, b=one, why="separate buildings with separate permits")
    merge(store, all_=True)
    assert not dupes(store, schema, "data_center")
    with pytest.raises(WriteError, match="recorded as different"):
        merge_entities(store, merged_away=two, kept=one, from_event=None, why="x")


def test_a_merged_name_becomes_an_alias(store, schema, planted, cfg):
    """D20c: found in the slice-4 golden — the merged-away name was contesting the
    kept name instead of becoming an alias of it."""
    a, b = planted
    merge(store, [merge_entities(store, merged_away=b, kept=a, from_event=None,
                                 why="same id").id])
    state = entity_state(store, schema.entity("data_center"), a, cfg, on=TODAY)
    assert state["name"].current.stored["value"] == "Abilene"
    assert not state["name"].is_contested
    assert "Crusoe Abilene Campus" in {v.stored["value"] for v in state["aliases"].values}


def test_a_veto_is_reported_only_where_it_decided_something(store, schema):
    site(store, schema, "Abilene")
    site(store, schema, "Midland")
    result = find(store, schema, "Abilene", "data_center", fields={"country": "GB"})
    assert [name for _, name, _ in result.vetoed] == ["Abilene"]


def test_context_is_not_counted_twice_or_from_the_name(store, schema):
    """Real data: two MPs for Dover sharing a surname, queried by name and seat.

    `constituency` and `constituency_at_date` are one field, and a shared surname
    is part of both names — so this is a near miss to show, not a proposal."""
    e = event(store, schema, "Natalie Elphicke, Dover")
    add_entity(store, schema, type_name="person",
               fields={"name": "Natalie Elphicke", "surname": "Elphicke",
                       "given_name": "Natalie", "parliament_member_id": "4795"},
               from_event=e, rejected_candidates="none")
    merge(store, all_=True)
    person = resolve_ref(store, schema, "Natalie Elphicke")
    add_claim(store, schema, entity_id=person, prop="constituency", raw="Dover",
              from_event=e, valid_from="2019-12-12", valid_to="2024-05-30")
    merge(store, all_=True)
    result = find(store, schema, "Charlie Elphicke", "person",
                  fields={"surname": "Elphicke", "constituency": "Dover"})
    assert [c.status for c in result.candidates] == ["near_miss"]
    assert not result.strong


def test_an_entity_is_shown_by_its_name_not_an_alias(store, schema):
    e = event(store, schema, "David Cameron")
    person = add_entity(store, schema, type_name="person",
                        fields={"name": "David Cameron", "surname": "Cameron",
                                "parliament_member_id": "1467"},
                        from_event=e, rejected_candidates="none").id
    add_claim(store, schema, entity_id=person, prop="aliases",
              raw="Lord Cameron of Chipping Norton", from_event=e)
    merge(store, all_=True)
    result = find(store, schema, "Lord Cameron of Chipping Norton", "person")
    assert result.candidates[0].name == "David Cameron"


# ------------------------------------------------------- place as a signal (D53)


def test_a_place_named_in_the_query_counts_against_a_site_elsewhere(store, schema):
    """"Crusoe Abilene Microsoft campus" once ranked a San Antonio site first. The
    query names a town the graph knows, so a site in another town is a near miss,
    listed after the one in the named town."""
    right = site(store, schema, "Crusoe Abilene Expansion", locality="Abilene")
    elsewhere = site(store, schema, "Microsoft Abilene SAT40", locality="San Antonio")
    result = find(store, schema, "Crusoe Abilene Microsoft campus", "data_center",
                  fields={"country": "US", "region": "TX"})
    ranked = [c.entity_id for c in result.candidates]
    assert ranked.index(right) < ranked.index(elsewhere)
    other = next(c for c in result.candidates if c.entity_id == elsewhere)
    assert other.status == "near_miss"
    assert "locality differs: abilene / san antonio" in other.reasons


def test_a_different_place_is_not_a_veto(store, schema):
    """A separator never hides a candidate: one source's suburb and another's city
    can name the same site, so a person still sees it."""
    a = site(store, schema, "Lancium Clean Campus", locality="Abilene")
    result = find(store, schema, "Lancium Clean Campus", "data_center",
                  fields={"country": "US", "region": "TX", "locality": "Taylor"})
    assert [c.entity_id for c in result.candidates] == [a]
    assert result.candidates[0].status == "match"        # an alias still matches
    assert not result.vetoed
