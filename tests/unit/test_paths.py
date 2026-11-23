"""Slice 13: how two entities are connected, if they are.

Built on the real captured sources, because the connections worth testing are
the ones that actually exist: an MP's declared donor is also a row in the company
register, and every MP who voted in a division is two hops from every other one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analects.core.config import load_config
from analects.core.importers import run_import
from analects.core.paths import (CROWDED, find_paths, render_paths)
from analects.core.relations import add_relation
from analects.core.sources import add_event
from analects.core.writes import add_entity, merge, resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"


@pytest.fixture
def politics(store, schema):
    """One MP, their register of interests, and the company register."""
    for name, path, published in [
            ("parliament-member", "members-api/4030.json", "2026-09-21"),
            ("parliament-interests", "interests-api/4030-interests.json", "2026-09-21"),
            ("companies-house", "companies-house/basic-subset.csv", "2026-09-01")]:
        run_import(store, schema, name, str(GOLDEN / path), published_at=published)
        merge(store, all_=True, policy="auto")
    return store


@pytest.fixture
def division(politics, schema):
    run_import(politics, schema, "parliament-votes",
               str(GOLDEN / "commonsvotes-api/division-2417.json"),
               published_at="2026-09-22")
    merge(politics, all_=True, policy="auto")
    return politics


def walk(store, schema, a, b, **kw):
    return find_paths(store, schema, resolve_ref(store, schema, a),
                      resolve_ref(store, schema, b), cfg=load_config(), **kw)


# ------------------------------------------------------ the chain that exists


def test_two_unrelated_sources_make_one_chain(politics, schema):
    """The slice in one assertion. The Members API and the Register of Interests
    know nothing of Companies House, and the graph walks from one to the other."""
    result = walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED")
    assert len(result.paths) == 1
    path = result.paths[0]
    assert path.length == 2
    assert [h.name for h in path.hops] == ["declared", "donor"]
    assert path.hops[-1].to_type == "organisation"


def test_every_hop_carries_its_own_evidence(politics, schema):
    path = walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED").paths[0]
    assert all(h.sources >= 1 and h.score > 0 for h in path.hops)
    assert all(h.value.evidence for h in path.hops)


def test_the_weakest_hop_is_the_path_and_it_is_named(politics, schema):
    """D40: a chain holds only if every link does, so the number reported is the
    one hop a researcher can go and check — never a product of all of them."""
    path = walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED").paths[0]
    assert path.score == min(h.score for h in path.hops)
    assert path.score == path.weakest.score
    text = render_paths(walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED"),
                        schema)
    assert "weakest link" in text and f"{path.score:.2f}" in text


def test_an_entity_is_connected_to_itself_by_nothing(politics, schema):
    result = walk(politics, schema, "Karl Turner", "Karl Turner")
    assert result.paths and result.paths[0].length == 0
    assert "the same entity" in render_paths(result, schema)


def test_a_path_reads_in_the_direction_the_entity_reads_it(politics, schema):
    """`declared` is the person's own word for an incoming edge, so it points
    forward; an edge with no alias keeps its `type.edge` name and points back."""
    path = walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED").paths[0]
    declared, donor = path.hops
    assert declared.direction == "in" and declared.reads_forward
    assert donor.direction == "out" and donor.reads_forward


# ------------------------------------------------------------ no path is news


def test_no_connection_says_how_hard_it_looked(politics, schema):
    """D40c: "no" is an answer, and an answer has to be checkable."""
    result = walk(politics, schema, "Karl Turner", "APATURA BATTERY LTD")
    assert result.paths == []
    text = render_paths(result, schema)
    assert "no connection within 4 hops" in text
    assert str(result.visited) in text
    assert "analects add relation" in text


def test_the_hop_limit_is_what_it_says(politics, schema):
    assert walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED",
                max_hops=1).paths == []
    assert walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED",
                max_hops=2).paths


def test_a_search_that_gave_up_early_does_not_claim_there_is_no_path(politics, schema):
    result = walk(politics, schema, "Karl Turner", "APATURA BATTERY LTD",
                  max_visits=1)
    assert not result.exhausted
    assert "stopped early" in render_paths(result, schema)


# --------------------------------------------- a crowded room is not a link


def test_a_division_connects_everyone_who_voted_in_it(division, schema):
    people = [r.entity_id for r in division.query(
        "SELECT DISTINCT entity_id FROM claims WHERE property='cast' "
        "AND status='merged'")]
    result = find_paths(division, schema, people[0], people[5], cfg=load_config())
    assert result.paths[0].length == 2
    assert [h.name for h in result.paths[0].hops] == ["cast", "person.cast"]


def test_the_crowd_is_disclosed_rather_than_presented_as_a_link(division, schema):
    """D40d: six hundred MPs vote in a division. Two of them being in it is
    shared participation, and a reader must not be able to mistake it."""
    people = [r.entity_id for r in division.query(
        "SELECT DISTINCT entity_id FROM claims WHERE property='cast' "
        "AND status='merged'")]
    result = find_paths(division, schema, people[0], people[5], cfg=load_config())
    vote = result.paths[0].hops[0].to_id
    assert result.degree[vote] > CROWDED
    text = render_paths(result, schema)
    assert "others reach it the same way" in text
    assert "shared participation rather than a link" in text


def test_max_degree_refuses_to_route_through_a_crowd(division, schema):
    people = [r.entity_id for r in division.query(
        "SELECT DISTINCT entity_id FROM claims WHERE property='cast' "
        "AND status='merged'")]
    result = find_paths(division, schema, people[0], people[5], cfg=load_config(),
                        max_degree=CROWDED)
    assert result.paths == [] and result.blocked >= 1
    assert "--max-degree" in render_paths(result, schema)


def test_how_someone_voted_travels_with_the_hop(division, schema):
    """A relation's attributes are part of the connection, not decoration."""
    people = [r.entity_id for r in division.query(
        "SELECT DISTINCT entity_id FROM claims WHERE property='cast' "
        "AND status='merged'")]
    result = find_paths(division, schema, people[0], people[5], cfg=load_config())
    decisions = [h.attributes.get("decision") for h in result.paths[0].hops]
    assert all(d in {"aye", "no"} for d in decisions)
    assert "decision=" in render_paths(result, schema)


# ------------------------------------------------- dated edges are real edges


def test_a_dated_edge_is_walked(politics, schema):
    """An interest declared on a date is filed under `events`, not `values`
    (D18e). Missing that made the walk blind to interests and to every vote."""
    path = walk(politics, schema, "Karl Turner", "NEIL HUDGELL LIMITED").paths[0]
    assert path.hops[0].name == "declared"


def test_an_edge_that_has_expired_is_not_a_current_connection(politics, schema):
    """D40b: Karl Turner held eight shadow posts and holds none of them now, so
    none of them connects him to anything today."""
    turner = resolve_ref(politics, schema, "Karl Turner")
    from analects.core.paths import _neighbours
    now = _neighbours(politics, schema, turner, load_config(), as_of=None,
                      known_at=None, include_rumoured=False)
    assert not any(edge == "holds" for edge, _, _, _ in now)
    then = _neighbours(politics, schema, turner, load_config(), as_of="2015-06-01",
                       known_at=None, include_rumoured=False)
    assert any(edge == "holds" for edge, _, _, _ in then)


# --------------------------------------------------------- what is not walked


@pytest.fixture
def rumour(store, schema):
    """Two invented sites, and an anonymously-sourced tenant linking them.

    Invented, because the fact IS the rumour: no captured source states one, and
    a made-up commercial relationship between two named real firms is not
    something to write down even in a test (D29b).
    """
    text = ("Kilbrae Works is operated by Hollin Energy, which also operates "
            "Northgate Park. People familiar with the matter say Hollin Energy "
            "has taken the Kilbrae hall for itself.")
    event, _, _ = add_event(
        store, schema.source_types, url="https://example.test/rumour",
        source_type="reporting", locator="¶2",
        quote="People familiar with the matter", text=text,
        published_at="2026-09-22")
    ids = {}
    for name, type_name, fields in [
            ("Northgate Park", "data_center", {"country": "GB", "region": "Fife"}),
            ("Kilbrae Works", "data_center", {"country": "GB", "region": "Fife"}),
            ("Hollin Energy", "organisation", {"type": "company"})]:
        ids[name] = add_entity(store, schema, type_name=type_name,
                               fields={"name": name, **fields},
                               from_event=event.id, rejected_candidates="none").id
    merge(store, all_=True, policy="auto")
    add_relation(store, schema, subject=ids["Northgate Park"], edge="owner",
                 object_=ids["Hollin Energy"], from_event=event.id)
    add_relation(store, schema, subject=ids["Kilbrae Works"], edge="tenant",
                 object_=ids["Hollin Energy"], from_event=event.id, kind="rumoured")
    merge(store, all_=True, policy="auto")
    return store


def test_a_rumoured_edge_is_not_walked_by_default(rumour, schema):
    """A path through a rumour reads as a fact, so it is not offered as one."""
    assert walk(rumour, schema, "Kilbrae Works", "Northgate Park").paths == []


def test_a_rumoured_edge_can_be_asked_for_and_is_marked(rumour, schema):
    result = walk(rumour, schema, "Kilbrae Works", "Northgate Park",
                  include_rumoured=True)
    assert result.paths and result.paths[0].rumoured
    text = render_paths(result, schema)
    assert "rumoured" in text
    assert "so the connection is too" in text


# ------------------------------------------------------------ several routes


def test_every_shortest_route_is_returned(store, schema):
    """Two sites share an owner AND a tenant. Both are the answer (D40)."""
    run_import(store, schema, "epoch-data-centers", str(GOLDEN / "epoch"),
               published_at="2026-09-21")
    merge(store, all_=True, policy="auto")
    result = walk(store, schema, "Colossus 2", "Colossus 1")
    assert len(result.paths) == 2
    assert {h.name for p in result.paths for h in p.hops} == {
        "owner", "tenant", "data_center.owner", "data_center.tenant"}
    assert "route 1 of 2" in render_paths(result, schema)


def test_a_route_never_walks_back_through_itself(store, schema):
    run_import(store, schema, "epoch-data-centers", str(GOLDEN / "epoch"),
               published_at="2026-09-21")
    merge(store, all_=True, policy="auto")
    for path in walk(store, schema, "Colossus 2", "Colossus 1").paths:
        ids = path.entity_ids()
        assert len(ids) == len(set(ids))


def test_a_merged_entity_is_one_node_on_the_path(store, schema):
    """D20b: an entity merged away is read as the one it was merged into, so a
    path through it is a path through one node, not two."""
    run_import(store, schema, "epoch-data-centers", str(GOLDEN / "epoch"),
               published_at="2026-09-21")
    merge(store, all_=True, policy="auto")
    result = walk(store, schema, "Colossus 2", "Colossus 1")
    assert result.paths
    assert all(h.to_id == resolve_ref(store, schema, h.to_id)
               for p in result.paths for h in p.hops)
