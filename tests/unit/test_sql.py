"""Slice 27: read-only SQL over what we believe, and saved queries (D50, D50b).
Invented names (D29b)."""

from __future__ import annotations

import json
import sqlite3

import pytest
import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core import views
from analects.core.sources import add_event
from analects.core.writes import add_entity, merge
from analects.mcp.server import handle_read, handle_write
from analects.packs.loader import PackError, load_schema

TEXT = "Kilbrae Compute runs the Alder, Birch and Cedar campuses in Texas and Ohio."


@pytest.fixture
def sites(store, schema):
    e, _, _ = add_event(store, schema.source_types, url="https://kilbrae.example/a",
                        source_type="press_release", locator="p.1", quote=TEXT, text=TEXT,
                        published_at="2026-09-01")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Kilbrae Compute", "type": "company"}, from_event=e.id,
                     rejected_candidates="none").id
    made = []
    for name, region, status, mw in (("Alder Campus", "TX", "construction", "300"),
                                     ("Birch Campus", "TX", "operational", "120"),
                                     ("Cedar Campus", "OH", "announced", None)):
        fields = {"name": name, "country": "US", "region": region, "status": status}
        if mw:
            fields["it_power_mw"] = mw
        made.append(add_entity(store, schema, type_name="data_center", fields=fields,
                               edges={"operator": org} if name != "Cedar Campus" else {},
                               from_event=e.id,
                               rejected_candidates=",".join(made) or "none").id)
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return made


def sql(store, schema, text, **kw):
    return views.run_sql(store, schema, text, **kw)


def test_a_type_view_has_a_column_per_property_and_edge(store, schema, sites):
    r = sql(store, schema, "SELECT name, region, it_power_mw, operator, claim_ids "
                           "FROM v_data_center ORDER BY it_power_mw DESC")
    assert r["columns"] == ["name", "region", "it_power_mw", "operator", "claim_ids"]
    assert [row[0] for row in r["rows"]] == ["Alder Campus", "Birch Campus", "Cedar Campus"]
    assert r["rows"][0][2] == 300 and r["rows"][0][3] == "Kilbrae Compute"
    assert json.loads(r["rows"][0][4])


def test_numbers_compare_as_numbers(store, schema, sites):
    r = sql(store, schema, "SELECT name FROM v_data_center WHERE it_power_mw > 200")
    assert r["rows"] == [["Alder Campus"]]


def test_named_parameters(store, schema, sites):
    r = sql(store, schema, "SELECT name FROM v_data_center WHERE region = :r ORDER BY name",
            params={"r": "TX"})
    assert [x[0] for x in r["rows"]] == ["Alder Campus", "Birch Campus"]


def test_a_row_limit_says_it_cut(store, schema, sites):
    r = sql(store, schema, "SELECT name FROM v_data_center", limit=2)
    assert len(r["rows"]) == 2 and r["truncated"]


@pytest.mark.parametrize("bad", [
    "DELETE FROM claims", "UPDATE claims SET status='merged'",
    "INSERT INTO watchlists(name, created_at) VALUES ('x', 'y')",
    "DROP TABLE claims", "CREATE TABLE x(y)", "ATTACH DATABASE ':memory:' AS m",
    "PRAGMA journal_mode = delete", "SELECT 1; DELETE FROM claims",
])
def test_nothing_but_a_select(store, schema, sites, bad):
    before = store.db.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    with pytest.raises(views.SqlError):
        sql(store, schema, bad)
    assert store.db.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == before


def test_a_runaway_query_is_stopped(store, schema, sites):
    with pytest.raises(views.SqlError, match="stopped after"):
        sql(store, schema, "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) "
                           "SELECT COUNT(*) FROM c", timeout=0.5)


def test_the_schema_lists_views_and_says_what_they_are(store, schema, sites):
    rows = {r["name"]: r for r in views.sql_schema(store, schema)}
    assert "v_data_center" in rows and "it_power_mw" in rows["v_data_center"]["columns"]
    assert "what we believe" in rows["current_values"]["about"]
    assert "raw" in rows["claims"]["about"]


def test_pack_queries_run_and_take_parameters(store, schema, sites):
    r = views.query_run(store, schema, "unnamed_operator_sites")
    assert [row[1] for row in r["rows"]] == ["Cedar Campus"]
    r = views.query_run(store, schema, "sites_of", params={"org": "Kilbrae"})
    assert len(r["rows"]) == 2
    power = views.query_run(store, schema, "power_by_region")
    assert ["US", "TX", "construction", 1, 300] in power["rows"]


def test_a_saved_query_shadows_a_packs_with_a_warning(store, schema, sites):
    views.query_save(store, schema, "texas", "SELECT name FROM v_data_center WHERE region='TX'",
                     "Texas sites")
    assert len(views.query_run(store, schema, "texas")["rows"]) == 2
    r = views.query_save(store, schema, "power_by_region", "SELECT 1 AS x")
    assert r["shadows_pack"]
    run = views.query_run(store, schema, "power_by_region")
    assert run["shadows_pack"] and run["rows"] == [[1]]
    with pytest.raises(views.SqlError, match="SELECT"):
        views.query_save(store, schema, "bad", "DELETE FROM claims")
    assert views.query_rm(store, "texas") and not views.query_rm(store, "texas")


def test_a_pack_query_that_is_not_a_select_or_does_not_compile(tmp_path, packs_dir):
    import shutil
    packs = tmp_path / "packs"
    shutil.copytree(packs_dir, packs)
    path = packs / "datacenter@0.1" / "pack.yaml"
    doc = yaml.safe_load(path.read_text())
    doc["queries"].append({"name": "oops", "description": "x", "sql": "DELETE FROM claims"})
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    with pytest.raises(PackError, match="not a SELECT"):
        load_schema(packs)
    doc["queries"][-1]["sql"] = "SELECT nope FROM v_data_center"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    assert any("oops" in p for p in views.validate_queries(load_schema(packs)))


def test_every_pack_query_compiles(schema):
    assert views.validate_queries(schema) == []


def test_export_for_datasette(store, schema, sites, tmp_path):
    r = views.export(store, schema, tmp_path / "analects.db")
    assert r["tables"]["v_data_center"] == 3
    conn = sqlite3.connect(tmp_path / "analects.db")
    assert conn.execute("SELECT COUNT(*) FROM v_data_center").fetchone()[0] == 3
    meta = json.loads((tmp_path / "metadata.json").read_text())
    assert "power_by_region" in meta["databases"]["analects"]["queries"]
    # it describes only what the file holds: no claims, so no entity page (D54)
    assert set(meta["databases"]["analects"]["tables"]) <= set(r["tables"])
    assert "entity" not in meta["databases"]["analects"]["queries"]


def test_the_pages_say_what_they_show(store, schema, sites):
    """D54: a front page, readable titles, the internals hidden, the entity page."""
    views.ensure(store, schema)
    meta = views.datasette_metadata(store, schema, "graph", base="/data/")
    db = meta["databases"]["graph"]
    front = meta["description_html"]                 # the front page is `/` (D68c)
    assert 'href="/data/graph/v_data_center">3 data centers</a>' in front
    assert "unverified_update" in front and "Built " in front
    # what it is about: the pack's own words, until a person writes their own
    assert meta["title"].startswith("Global data center buildout")
    assert "by status" in front and "rest on two or more independent sources" in front
    # a type nothing is held of is hidden, with the questions that read only it
    assert db["tables"]["v_person"]["hidden"] and "members_by_party" not in db["queries"]
    t = db["tables"]
    assert t["v_data_center"]["title"] == "Data centers — what we believe now"
    assert t["v_data_center"]["columns"]["it_power_mw"] == "in MW"
    assert "standing" in t["current_values"]["columns"]
    for internal in ("leases", "bundles", "captures", "judgements", "meta", "entities"):
        assert t[internal]["hidden"], internal
    for shown in ("claims", "events", "sources", "current_values"):
        assert not t[shown].get("hidden"), shown
    assert t["sources"]["label_column"] == "url"
    assert db["queries"]["entity"]["params"] == ["id"]
    assert db["queries"]["sites_of"]["title"] == "Sites of"
    assert views.plural("person") == "People" and views.plural("utility") == "Utilities"


def test_the_front_page_is_grouped_by_pack_and_the_database_page_lists_tables(
        store, schema, sites):
    """D68c: `/` says what the graph holds, a heading per pack with its types;
    the database page is the tables behind it, pointing back to the front page."""
    views.ensure(store, schema)
    meta = views.datasette_metadata(store, schema, "graph", base="/data/")
    front = meta["description_html"]
    heading = front.index("<h4>Global data center buildout")
    assert heading < front.index('href="/data/graph/v_data_center"')
    db = meta["databases"]["graph"]["description_html"]
    assert 'href="/data/"' in db and "the front page" in db
    assert "What it holds" not in db and "v_data_center" not in db


def test_a_graph_can_say_what_it_is_about(store, schema, sites, tmp_path, monkeypatch):
    """`title` and `about` in analects.yaml (or dataset.yaml) lead the front page (D54)."""
    import yaml
    from analects.core.config import config_path, load_config
    config_path().write_text(yaml.safe_dump({"title": "Texas AI campuses",
                                             "about": "Every AI campus planned in Texas."}))
    views.ensure(store, schema)
    meta = views.datasette_metadata(store, schema, "graph", cfg=load_config())
    assert meta["title"] == "Texas AI campuses"
    assert "Every AI campus planned in Texas." in meta["description_html"]


def test_cli_and_mcp_agree(store, schema, sites):
    q = "SELECT name, status FROM v_data_center ORDER BY name"
    out = CliRunner().invoke(app, ["sql", q, "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["rows"] == handle_read("sql", text=q)["rows"]
    out = CliRunner().invoke(app, ["sql", "DELETE FROM claims"])
    assert out.exit_code == 1 and "read-only" in out.output
    assert handle_read("sql", text="DELETE FROM claims")["ok"] is False
    out = CliRunner().invoke(app, ["query", "run", "sites_of", "--param", "org=Kilbrae"])
    assert "Alder Campus" in out.output
    assert handle_read("query_run", name="sites_of", params={"org": "Kilbrae"})["rows"]
    assert handle_write("query_save", name="ohio",
                        text="SELECT name FROM v_data_center WHERE region='OH'")["ok"]
    assert handle_read("query_run", name="ohio")["rows"] == [["Cedar Campus"]]
    out = CliRunner().invoke(app, ["query", "--type", "data_center", "--columns",
                                   "region,it_power_mw", "--sort", "it_power_mw", "--desc",
                                   "--json"])
    rows = json.loads(out.output)
    assert [r["name"] for r in rows] == ["Alder Campus", "Birch Campus", "Cedar Campus"]
    assert rows[0]["it_power_mw"] == 300 and rows[0]["claim_ids"]
    via = handle_read("query", type="data_center", columns=["region"], sort="it_power_mw",
                      desc=True)
    assert [m["name"] for m in via["matches"]] == [r["name"] for r in rows]


def test_export_never_overwrites_by_accident(store, schema, sites, tmp_path):
    from pathlib import Path
    with pytest.raises(views.SqlError, match="the graph itself"):
        views.export(store, schema, Path(store.path))
    views.export(store, schema, tmp_path / "deep" / "analects.db")
    with pytest.raises(views.SqlError, match="--force"):
        views.export(store, schema, tmp_path / "deep" / "analects.db")
    views.export(store, schema, tmp_path / "deep" / "analects.db", force=True)


def test_a_number_on_the_command_line_compares_as_a_number(store, schema, sites):
    out = CliRunner().invoke(app, ["sql", "SELECT name FROM v_data_center WHERE it_power_mw > :mw",
                                   "--param", "mw=200"])
    assert "Alder Campus" in out.output and "Birch" not in out.output


def test_a_scope_shows_on_the_front_page_before_its_type_holds_anything(store, schema):
    # a new graph's first scope is tracked before its first sweep finds anything
    out = CliRunner().invoke(app, ["scope", "add", "scottish-sites", "--type", "data_center",
                                   "--criteria", "every planned campus", "--where", "country=GB"])
    assert out.exit_code == 0, out.output
    views.ensure(store, schema)
    front = views.datasette_metadata(store, schema, "graph", base="/data/")["description_html"]
    assert "scottish-sites" in front
