"""Relations: an edge is a claim whose value is an entity (D9b).

The point of that design is that relations get valid ranges, contested handling,
retraction, rumours and scoring for free. These tests check that they really do,
and that a relationship written from either end is the SAME row (D9).
"""

from __future__ import annotations

from datetime import date

import pytest

from analects.core.claims import history, relation_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.read import get_entity, render_entity
from analects.core.relations import add_relation, entity_label
from analects.core.sources import add_event
from analects.core.writes import WriteError, add_entity, merge

TODAY = date(2026, 3, 20)


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def event(store, schema, url="https://sec.gov/filing", quote="Crusoe operates the site",
          source_type="primary_filing", published_at="2026-01-10"):
    ev, _, _ = add_event(store, schema.source_types, url=url, source_type=source_type,
                         locator="p.1", quote=quote, text=quote,
                         published_at=published_at)
    return ev


@pytest.fixture
def world(store, schema):
    """A site, two operators and a permit — enough to exercise every shape."""
    ev = event(store, schema)
    site = add_entity(store, schema, type_name="data_center",
                      fields={"name": "Abilene", "country": "US", "region": "TX"},
                      from_event=ev.id, rejected_candidates="none").id
    crusoe = add_entity(store, schema, type_name="organisation",
                        fields={"name": "Crusoe", "type": "company"},
                        from_event=ev.id, rejected_candidates="none").id
    oracle = add_entity(store, schema, type_name="organisation",
                        fields={"name": "Oracle", "type": "company"},
                        from_event=ev.id, rejected_candidates="none").id
    permit = add_entity(store, schema, type_name="permit",
                        fields={"title": "Air permit 2026-114",
                                "authority": "TCEQ", "permit_type": "air"},
                        from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True)
    return {"site": site, "crusoe": crusoe, "oracle": oracle, "permit": permit,
            "event": ev.id}


def relate(store, schema, subject, edge, object_, *, event_id=None, **kw):
    result = add_relation(store, schema, subject=subject, edge=edge, object_=object_,
                          from_event=event_id, **kw)
    merge(store, all_=True)
    return result


def state(store, schema, entity_id, cfg, type_name="data_center", **kw):
    return relation_state(store, schema, entity_id, type_name, cfg, on=TODAY, **kw)


# --------------------------------------------------------------- one direction


def test_a_relationship_is_stored_once(store, schema, world, cfg):
    """D9: writing the alias stores the canonical row, not a second one."""
    relate(store, schema, world["site"], "has_permit", world["permit"],
           event_id=world["event"])
    rows = store.query("SELECT * FROM claims WHERE property='for'")
    assert len(rows) == 1
    assert rows[0].entity_id == world["permit"]        # stored on the permit side


def test_both_ends_can_read_it(store, schema, world, cfg):
    relate(store, schema, world["site"], "has_permit", world["permit"],
           event_id=world["event"])

    out, _ = state(store, schema, world["permit"], cfg, "permit")
    assert out["for"].current.stored["label"] == "Abilene"

    _, incoming = state(store, schema, world["site"], cfg)
    assert "has_permit" in incoming                     # the site's own alias name


def test_writing_from_either_end_is_the_same_row(store, schema, world, cfg):
    relate(store, schema, world["permit"], "for", world["site"],
           event_id=world["event"])
    ev2 = event(store, schema, url="https://tceq.test/docket",
                quote="the permit covers the Abilene campus", source_type="official_record")
    relate(store, schema, world["site"], "has_permit", world["permit"], event_id=ev2.id)

    rows = store.query("SELECT * FROM claims WHERE property='for'")
    assert len(rows) == 2                               # two claims...
    out, _ = state(store, schema, world["permit"], cfg, "permit")
    assert out["for"].current.independent_sources == 2  # ...corroborating one fact


def test_an_incoming_edge_lists_every_subject(store, schema, world, cfg):
    """Found while building: incoming claims must group by the OTHER entity."""
    ev = event(store, schema)
    second = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Lancium", "country": "US", "region": "TX"},
                        from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True)
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"])
    relate(store, schema, second, "operator", world["crusoe"], event_id=ev.id)

    _, incoming = state(store, schema, world["crusoe"], cfg, "organisation")
    labels = {v.stored["label"] for v in incoming["← data_center.operator"].values}
    assert labels == {"Abilene", "Lancium"}


# ------------------------------------------------- inherited from the claims engine


def test_an_operator_change_is_two_valid_ranges(store, schema, world, cfg):
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"], valid_from="2024-01-01", valid_to="2025-12-31")
    ev = event(store, schema, url="https://sec.gov/8k",
               quote="Oracle assumed operations in January 2026",
               published_at="2026-01-20")
    relate(store, schema, world["site"], "operator", world["oracle"], event_id=ev.id,
           valid_from="2026-01-01")

    out, _ = state(store, schema, world["site"], cfg)
    assert out["operator"].current.stored["label"] == "Oracle"

    out_then, _ = state(store, schema, world["site"], cfg, as_of="2025-06-01")
    assert out_then["operator"].current.stored["label"] == "Crusoe"


def test_two_sources_disagreeing_on_the_operator_is_contested(store, schema, world, cfg):
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"])
    ev = event(store, schema, url="https://trade.test/abilene",
               quote="Oracle runs the Abilene campus", source_type="reporting",
               published_at="2026-02-01")
    relate(store, schema, world["site"], "operator", world["oracle"], event_id=ev.id)

    out, _ = state(store, schema, world["site"], cfg)
    assert out["operator"].is_contested
    assert out["operator"].current.stored["label"] == "Crusoe"    # the filing wins


def test_a_rumoured_relation_never_becomes_current(store, schema, world, cfg):
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"])
    ev = event(store, schema, url="https://insider.test/x",
               quote="people familiar say Oracle will take over",
               source_type="reporting", published_at="2026-03-01")
    relate(store, schema, world["site"], "operator", world["oracle"], event_id=ev.id,
           kind="rumoured")
    out, _ = state(store, schema, world["site"], cfg)
    assert out["operator"].current.stored["label"] == "Crusoe"
    assert out["operator"].rumours


def test_a_relation_can_be_retracted(store, schema, world, cfg):
    relate(store, schema, world["site"], "tenant", world["oracle"],
           event_id=world["event"])
    ev = event(store, schema, url="https://sec.gov/correction",
               quote="the tenant disclosure was withdrawn", published_at="2026-02-01")
    relate(store, schema, world["site"], "tenant", world["oracle"], event_id=ev.id,
           retract=True)
    out, _ = state(store, schema, world["site"], cfg)
    assert not out["tenant"].values


def test_multi_edges_hold_a_set(store, schema, world, cfg):
    relate(store, schema, world["site"], "tenant", world["oracle"],
           event_id=world["event"])
    relate(store, schema, world["site"], "tenant", world["crusoe"],
           event_id=world["event"])
    out, _ = state(store, schema, world["site"], cfg)
    assert {v.stored["label"] for v in out["tenant"].values} == {"Oracle", "Crusoe"}


def test_relations_appear_in_history(store, schema, world, cfg):
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"])
    rows = history(store, world["site"], "operator", cfg, on=TODAY)
    assert rows and rows[0]["value"]["label"] == "Crusoe"


# ----------------------------------------------------------------- validation


def test_the_object_type_is_checked(store, schema, world):
    with pytest.raises(WriteError, match="points at"):
        add_relation(store, schema, subject=world["site"], edge="operator",
                     object_=world["permit"], from_event=world["event"])


def test_an_unknown_edge_lists_the_known_ones(store, schema, world):
    with pytest.raises(WriteError, match="Known edges"):
        add_relation(store, schema, subject=world["site"], edge="landlord",
                     object_=world["crusoe"], from_event=world["event"])


def test_a_static_edge_takes_no_valid_range(store, schema, world):
    with pytest.raises(WriteError, match="static"):
        add_relation(store, schema, subject=world["permit"], edge="for",
                     object_=world["site"], from_event=world["event"],
                     valid_from="2026-01-01")


def test_edge_attributes_are_checked(store, schema):
    """`cast` carries decision=aye|no|…; anything else is refused."""
    ev, _, _ = add_event(store, schema.source_types, url="https://parliament.test/d1",
                         source_type="official_record", locator="division 42",
                         quote="Starmer voted Aye", text="Starmer voted Aye",
                         published_at="2026-02-01")
    person = add_entity(store, schema, type_name="person",
                        fields={"name": "Keir Starmer", "surname": "Starmer",
                                "house": "commons", "parliament_member_id": "4514"},
                        from_event=ev.id, rejected_candidates="none").id
    vote = add_entity(store, schema, type_name="vote",
                      fields={"title": "Second reading", "date": "2026-02-01",
                              "house": "commons", "division_id": "42"},
                      from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True)

    add_relation(store, schema, subject=person, edge="cast", object_=vote,
                 from_event=ev.id, attributes={"decision": "aye"})
    merge(store, all_=True)

    with pytest.raises(WriteError, match="not allowed"):
        add_relation(store, schema, subject=person, edge="cast", object_=vote,
                     from_event=ev.id, attributes={"decision": "maybe"})
    with pytest.raises(WriteError, match="no attribute"):
        add_relation(store, schema, subject=person, edge="cast", object_=vote,
                     from_event=ev.id, attributes={"mood": "grumpy"})


def test_the_same_vote_two_ways_is_contested(store, schema, cfg):
    """Attributes are part of the value: aye and no on one division conflict."""
    ev, _, _ = add_event(store, schema.source_types, url="https://parliament.test/d1",
                         source_type="official_record", locator="division 42",
                         quote="voted Aye", text="voted Aye", published_at="2026-02-01")
    person = add_entity(store, schema, type_name="person",
                        fields={"name": "A Member", "surname": "Member",
                                "house": "commons", "parliament_member_id": "1"},
                        from_event=ev.id, rejected_candidates="none").id
    vote = add_entity(store, schema, type_name="vote",
                      fields={"title": "Second reading", "date": "2026-02-01",
                              "house": "commons", "division_id": "42"},
                      from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True)
    add_relation(store, schema, subject=person, edge="cast", object_=vote,
                 from_event=ev.id, attributes={"decision": "aye"}, on="2026-02-01")
    ev2, _, _ = add_event(store, schema.source_types, url="https://twfy.test/d1",
                          source_type="aggregator", locator="division 42",
                          quote="recorded as No", text="recorded as No",
                          published_at="2026-02-02")
    add_relation(store, schema, subject=person, edge="cast", object_=vote,
                 from_event=ev2.id, attributes={"decision": "no"}, on="2026-02-01")
    merge(store, all_=True)

    out, _ = relation_state(store, schema, person, "person", cfg, on=TODAY)
    decisions = {v.stored["attributes"]["decision"] for v in out["cast"].events}
    assert decisions == {"aye", "no"}
    assert out["cast"].is_contested            # two accounts of ONE event conflict


def test_a_required_edge_warns_when_derived(store, schema, world):
    result = add_relation(store, schema, subject=world["site"], edge="operator",
                          object_=world["crusoe"], from_event=world["event"],
                          kind="derived", method="from_permit_applicant")
    assert any("evidence_policy" in w for w in result.warnings)


# ------------------------------------------------------- creation and rendering


def test_an_edge_at_creation_satisfies_create_requires(store, schema, world):
    """Slices 0 and 1 always warned "thin creation" because edges did not exist."""
    ev = event(store, schema)
    result = add_entity(store, schema, type_name="data_center",
                        fields={"name": "New Site", "country": "US"},
                        edges={"operator": world["crusoe"]}, from_event=ev.id,
                        rejected_candidates="none")
    assert not any("thin creation" in w for w in result.warnings)


def test_get_renders_both_directions(store, schema, world, cfg):
    relate(store, schema, world["site"], "operator", world["crusoe"],
           event_id=world["event"])
    site_view = get_entity(store, schema, world["site"], cfg=cfg, on=TODAY)
    assert "operator" in render_entity(site_view, schema, cfg)

    org_view = get_entity(store, schema, world["crusoe"], cfg=cfg, on=TODAY)
    text = render_entity(org_view, schema, cfg)
    assert "data_center.operator" in text and "Abilene" in text


def test_entity_label_falls_back_to_the_id(store, schema, world):
    assert entity_label(store, world["crusoe"]) == "Crusoe"
    assert entity_label(store, "en_missing") == "en_missing"


def test_an_entity_is_found_by_its_own_name_field(store, schema, world):
    """Found in a live run: a permit is named by `title`, not `name`.

    `analects get "Air permit 2026-114"` used to fail because lookup only ever
    searched the `name` property.
    """
    from analects.core.writes import resolve_ref

    assert resolve_ref(store, schema, "Air permit 2026-114") == world["permit"]
    assert resolve_ref(store, schema, "abilene") == world["site"]


def test_a_relation_shows_the_other_entity_s_own_label(store, schema, world, cfg):
    relate(store, schema, world["site"], "has_permit", world["permit"],
           event_id=world["event"])
    _, incoming = state(store, schema, world["site"], cfg)
    assert incoming["has_permit"].values[0].stored["label"] == "Air permit 2026-114"
