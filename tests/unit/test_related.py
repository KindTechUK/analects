"""Slice 27: what sits closest to an entity over current relations (D50c).
Invented names (D29b)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.related import related, render_related
from analects.core.sources import add_event
from analects.core.relations import add_relation
from analects.core.writes import add_entity, merge
from analects.mcp.server import handle_read

TEXT = "Kilbrae Compute, Loma Power and Ridge Grid work on campuses in Texas."


@pytest.fixture
def graph(store, schema):
    """Kilbrae operates Alder and Birch; Alder is developed by Loma; Birch by Ridge;
    a hub utility serves every site, including four others."""
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/a",
                        source_type="press_release", locator="p.1", quote=TEXT, text=TEXT,
                        published_at="2026-09-01")
    made: dict[str, str] = {}

    def org(name):
        made[name] = add_entity(store, schema, type_name="organisation",
                                fields={"name": name, "type": "company"}, from_event=e.id,
                                rejected_candidates=",".join(made.values()) or "none").id

    def site(name, **edges):
        made[name] = add_entity(store, schema, type_name="data_center",
                                fields={"name": name, "country": "US", "region": "TX"},
                                edges={k: made[v] for k, v in edges.items()}, from_event=e.id,
                                rejected_candidates=",".join(made.values()) or "none").id
    for name in ("Kilbrae Compute", "Loma Power", "Ridge Grid", "Far Away Co"):
        org(name)
    made["Hub Utility"] = add_entity(store, schema, type_name="utility",
                                     fields={"name": "Hub Utility"}, from_event=e.id,
                                     rejected_candidates="none").id
    site("Alder", operator="Kilbrae Compute", developer="Loma Power")
    site("Birch", operator="Kilbrae Compute", developer="Ridge Grid")
    for n in range(4):
        site(f"Other {n}")
    site("Distant", operator="Far Away Co")
    merge(store, all_=True, confirm=["entity"], schema=schema)
    for name in ("Alder", "Birch", "Other 0", "Other 1", "Other 2", "Other 3", "Distant"):
        add_relation(store, schema, subject=made[name], edge="served_by",
                     object_=made["Hub Utility"], from_event=e.id)
    merge(store, all_=True, schema=schema, policy="auto")
    return made


def names(r):
    return [x["name"] for x in r["results"]]


def test_direct_neighbours_rank_first_and_each_has_a_route(store, schema, graph):
    r = related(store, schema, graph["Kilbrae Compute"], limit=20)
    assert set(names(r)[:2]) == {"Alder", "Birch"}
    assert names(r).index("Loma Power") < names(r).index("Far Away Co")
    assert all(x["route"] for x in r["results"])
    assert "not evidence" in render_related(r)


def test_a_hub_is_discounted(store, schema, graph):
    r = related(store, schema, graph["Kilbrae Compute"], type_name="organisation")
    assert names(r)[:2] == sorted(["Loma Power", "Ridge Grid"]) or \
        set(names(r)[:2]) == {"Loma Power", "Ridge Grid"}


def test_edges_and_type_narrow_it(store, schema, graph):
    r = related(store, schema, graph["Kilbrae Compute"], edges=["operator"])
    assert set(names(r)) == {"Alder", "Birch"}
    r = related(store, schema, graph["Kilbrae Compute"], type_name="utility")
    assert names(r) == ["Hub Utility"]


def test_an_entity_with_no_relations(store, schema, graph):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/b",
                        source_type="press_release", locator="p.1", quote=TEXT, text=TEXT)
    lone = add_entity(store, schema, type_name="organisation",
                      fields={"name": "Lone Holdings", "type": "company"}, from_event=e.id,
                      rejected_candidates=",".join(graph.values())).id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    r = related(store, schema, lone)
    assert r["results"] == [] and "no current relations" in r["note"]


def test_cli_and_mcp_agree(store, schema, graph):
    out = CliRunner().invoke(app, ["related", "Kilbrae Compute", "--limit", "3"])
    assert out.exit_code == 0, out.output
    via = handle_read("related", entity="Kilbrae Compute", limit=3)
    assert [x["name"] for x in via["results"]][0] in out.output
