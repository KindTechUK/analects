"""Slice 28: Datasette at /data behind the same GitHub sign-in (D51e).
Invented people and sites (D29b)."""

from __future__ import annotations

import httpx2
import pytest
import yaml

from tests.unit.serve_fixture import Peer

pytest.importorskip("datasette")

TEXT = "Kilbrae Compute is building the Alder campus in Loma County, Texas."


@pytest.fixture
def peer(tmp_path, packs_dir, monkeypatch):
    p = Peer(tmp_path, packs_dir, monkeypatch)
    yield p
    p.stop()


def browser(peer, login: str) -> httpx2.Client:
    """A browser that has signed in to /data through GitHub as `login`."""
    peer.signing_in_as = login
    b = httpx2.Client(base_url=peer.url, follow_redirects=True, timeout=30)
    r = b.get("/data/")
    assert r.status_code == 200, r.text[:300]
    return b


def test_data_needs_signing_in(peer):
    r = httpx2.get(f"{peer.url}/data/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("/data/login")
    r = httpx2.get(f"{peer.url}/data/login", follow_redirects=False)
    assert "/fake-github/login/oauth/authorize" in r.headers["location"]


def test_an_unlisted_login_gets_no_page(peer):
    peer.signing_in_as = "stranger-gh"
    r = httpx2.get(f"{peer.url}/data/", follow_redirects=True)
    assert r.status_code == 403 and "not a listed contributor" in r.text


def test_a_signed_in_browser_reads_what_we_believe_fresh(peer):
    ann = peer.client("ann-gh")
    ops = [{"op": "event", "as": "$e", "source": "https://k.example/a", "type": "press_release",
            "locator": "p.1", "quote": TEXT, "text": TEXT},
           {"op": "entity", "as": "$s", "type": "data_center", "from": "$e",
            "fields": {"name": "Alder Campus", "country": "US", "region": "TX",
                       "status": "construction"}, "rejected_candidates": "none"}]
    assert ann.call("write", {"op": "ops", "ops": ops})["ok"]
    assert ann.call("review", {"op": "merge", "all": True, "confirm": ["entity"],
                               "by": "user", "why": "fixture"})["ok"]
    b = browser(peer, "ann-gh")
    got = b.get("/data/graph/v_data_center.json?_shape=array")
    rows = got.json()
    assert isinstance(rows, list), got.text[:400]
    assert [r["name"] for r in rows] == ["Alder Campus"] and rows[0]["claim_ids"]
    q = b.get("/data/graph/sites_of.json?org=&_shape=array")
    assert q.status_code == 200
    # an id opens the entity, value by value with its quote (D54)
    page = b.get("/data/graph/v_data_center")
    assert f'href="/data/graph/entity?id={rows[0]["id"]}"' in page.text
    assert "claim" in page.text and "claims?id__in=" in page.text
    entity = b.get(f"/data/graph/entity.json?id={rows[0]['id']}&_shape=array").json()
    assert {r["quote"] for r in entity} == {TEXT}
    assert "1 data center<" in b.get("/data/").text            # the front page (D68c)
    tables = b.get("/data/graph").text                         # the tables, pointing back
    assert "the front page" in tables and "1 data center<" not in tables
    down = b.get("/data/graph.db")
    assert down.status_code in (403, 404)                  # no download of the graph


def test_sql_through_datasette_stays_read_only(peer):
    b = browser(peer, "ben-gh")
    r = b.get("/data/graph.json", params={"sql": "DELETE FROM claims"})
    assert r.status_code >= 400 or "error" in r.text.lower()
    r = b.get("/data/graph.json", params={"sql": "SELECT count(*) AS n FROM claims",
                                          "_shape": "array"})
    assert r.json() == [{"n": 0}]
    assert b.get("/data/serve.json").status_code == 404        # sign-in state is not served


def test_signing_out_and_being_removed(peer):
    b = browser(peer, "ben-gh")
    b.get("/data/logout")
    r = b.get("/data/", follow_redirects=False)
    assert r.status_code == 302
    b = browser(peer, "ben-gh")
    f = peer.cfg.dataset / "contributors.yaml"
    doc = yaml.safe_load(f.read_text())
    del doc["contributors"]["ben"]
    f.write_text(yaml.safe_dump(doc))
    r = b.get("/data/", follow_redirects=False)
    assert r.status_code == 302


def test_a_query_saved_later_appears_without_a_restart(store, schema):
    """D54: freshness refreshes what the pages say, not only the table."""
    from pathlib import Path

    from analects.core.store import open_store
    from analects.core.views import query_save
    from analects.serve import data
    graph = Path(store.path)
    ds, _ = data.build(graph, schema, lambda: open_store(graph))
    queries = lambda: ds.metadata("queries", database=graph.stem) or {}
    assert "tallest" not in queries()
    query_save(store, schema, "tallest", "SELECT name FROM current_values", "the lot")
    fresh = data.Freshness(lambda: open_store(graph), schema, ds, graph)
    fresh.last = 0
    fresh()
    assert queries()["tallest"]["title"] == "Tallest"


def test_packs_recorded_while_the_pages_are_open_are_read_without_a_restart(store, schema):
    """D68: the pages load the graph's recorded packs again when they refresh."""
    from pathlib import Path

    from typer.testing import CliRunner

    from analects.cli.main import app
    from analects.core.config import graph_schema
    from analects.core.store import open_store
    from analects.core.writes import merge
    from analects.serve import data
    from tests.unit.test_graph_packs import held_sites
    graph = Path(store.path)
    assert CliRunner().invoke(app, ["init", "--pack", "politician-uk@0.1"]).exit_code == 0
    opened = graph_schema(graph)
    ds, _ = data.build(graph, opened, lambda: open_store(graph))
    fresh = data.Freshness(lambda: open_store(graph), opened, ds, graph)
    assert CliRunner().invoke(app, ["init", "--pack", "datacenter@0.1"]).exit_code == 0
    held_sites(store, schema)
    merge(store, all_=True, confirm=["entity"], schema=schema)
    fresh.last = 0
    fresh()
    assert "v_data_center" in ds.metadata("description_html")
