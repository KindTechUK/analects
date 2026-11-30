"""D68: a graph records the packs it is built on, its title and what it is about.

`analects init --pack … --title … --about …` records them in the graph itself, so two
graphs on one machine can be about different things, and a graph loads only the
types it asked for.
"""

from __future__ import annotations

import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core import views
from analects.core.config import load_config
from analects.core.sources import add_event
from analects.core.writes import add_entity

TEXT = "Kilbrae Compute will build Alder Campus, a 300 MW data center."


def analects(*args):
    return CliRunner().invoke(app, list(args))


def held_sites(store, schema, n=3):
    e, _, _ = add_event(store, schema.source_types, url="https://kilbrae.example/a",
                        source_type="press_release", locator="p.1", quote=TEXT, text=TEXT,
                        published_at="2026-09-01")
    for i in range(n):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": f"Alder Campus {i}", "country": "US", "region": "TX"},
                   from_event=e.id, rejected_candidates="none")


def test_a_graph_loads_only_the_packs_it_recorded(store):
    out = analects("init", "--pack", "politician-uk@0.1", "--title", "Council votes",
             "--about", "How councillors voted.")
    assert out.exit_code == 0, out.output
    shown = analects("schema", "show").output
    assert "politician-uk@0.1:" in shown and "_shared@0.1:" in shown   # imports come too
    assert "datacenter@0.1:" not in shown


def test_a_pack_brings_the_packs_it_imports(store):
    # a permit is decided in a committee's vote, a type the politics pack holds
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    shown = analects("schema", "show").output
    for ref in ("datacenter@0.1:", "politician-uk@0.1:", "_shared@0.1:"):
        assert ref in shown


def test_a_graph_that_recorded_nothing_loads_every_pack(store):
    shown = analects("schema", "show").output
    for ref in ("datacenter@0.1:", "_shared@0.1:", "politician-uk@0.1:"):
        assert ref in shown


def test_an_unknown_pack_is_refused_with_what_there_is(store):
    out = analects("init", "--pack", "nosuch@0.1")
    assert out.exit_code == 1
    assert "nosuch@0.1" in out.output and "datacenter@0.1" in out.output


def test_a_pack_whose_types_are_held_cannot_be_dropped(store, schema):
    held_sites(store, schema, n=1)
    out = analects("init", "--pack", "politician-uk@0.1")
    assert out.exit_code == 1
    assert "data_center" in out.output and "datacenter@0.1" in out.output
    assert "datacenter@0.1:" in analects("schema", "show").output   # nothing was recorded


def test_a_dataset_pins_only_the_recorded_packs(store, tmp_path):
    assert analects("init", "--pack", "politician-uk@0.1").exit_code == 0
    out = analects("dataset", "init", str(tmp_path / "ds"))
    assert out.exit_code == 0, out.output
    doc = yaml.safe_load((tmp_path / "ds" / "dataset.yaml").read_text())
    assert doc["packs"] == ["_shared@0.1", "politician-uk@0.1"]


def test_the_front_page_leads_with_the_recorded_title(store, schema, tmp_path, monkeypatch):
    held_sites(store, schema)
    assert analects("init", "--title", "Kilbrae watch",
              "--about", "Every campus Kilbrae Compute plans.").exit_code == 0
    views.ensure(store, schema)
    meta = views.datasette_metadata(store, schema, "graph", cfg=load_config())
    assert meta["title"] == "Kilbrae watch"
    assert "Every campus Kilbrae Compute plans." in meta["description_html"]

    # a dataset's own title is shared by everyone who works on it, and wins
    ds = tmp_path / "ds"
    ds.mkdir()
    (ds / "dataset.yaml").write_text(yaml.safe_dump({"format": "kg-dataset/1",
                                                     "title": "Texas AI campuses"}))
    monkeypatch.setenv("ANALECTS_DATASET", str(ds))
    meta = views.datasette_metadata(store, schema, "graph", cfg=load_config())
    assert meta["title"] == "Texas AI campuses"


def test_a_dataset_carries_the_title_the_graph_recorded(store, tmp_path):
    # analects.yaml is per person and may hold an older title; the graph's own is the one
    # its collaborators should see
    (tmp_path / "analects.yaml").write_text(yaml.safe_dump({"title": "An older title"}))
    assert analects("init", "--title", "Kilbrae watch", "--about", "Every Kilbrae campus.").exit_code == 0
    assert analects("dataset", "init", str(tmp_path / "ds")).exit_code == 0
    doc = yaml.safe_load((tmp_path / "ds" / "dataset.yaml").read_text())
    assert (doc["title"], doc["about"]) == ("Kilbrae watch", "Every Kilbrae campus.")


def test_mcp_checks_a_dataset_against_every_pack_as_the_cli_does(
        store, schema, tmp_path, monkeypatch):
    from analects.core.bundles import dataset_init, export
    from analects.mcp.server import handle_read, handle_write
    held_sites(store, schema)
    ds = tmp_path / "ds"
    dataset_init(ds, schema, load_config())
    export(store, schema, ds)
    # the graph the server opens by default records only the politics pack
    monkeypatch.setenv("ANALECTS_DB", str(tmp_path / "votes.db"))
    assert analects("init", "--pack", "politician-uk@0.1").exit_code == 0
    checked = handle_read("verify", dataset=str(ds))
    assert checked.get("verified"), checked
    r = handle_write("rebuild", dataset=str(ds), into=str(tmp_path / "m.db"))
    assert r["ok"], r
    cli = analects("rebuild", str(ds), "--into", str(tmp_path / "c.db"))
    assert cli.exit_code == 0, cli.output


def test_a_graph_whose_path_has_a_hash_still_reads_its_packs(store, tmp_path, monkeypatch):
    folder = tmp_path / "votes#2026"
    folder.mkdir()
    monkeypatch.setenv("ANALECTS_DB", str(folder / "graph.db"))
    assert analects("init", "--pack", "politician-uk@0.1").exit_code == 0
    assert "datacenter@0.1:" not in analects("schema", "show").output
    assert not (tmp_path / "votes").exists()      # no stray file where the # cut the path


def test_a_graph_in_a_dataset_passes_on_the_dataset_title(store, tmp_path, monkeypatch):
    # the dataset's title is the one its pages show, so a new dataset takes it too
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "dataset.yaml").write_text(yaml.safe_dump({"format": "kg-dataset/1",
                                                         "title": "Texas AI campuses"}))
    assert analects("init", "--title", "Kilbrae watch").exit_code == 0
    monkeypatch.setenv("ANALECTS_DATASET", str(shared))
    assert analects("dataset", "init", str(tmp_path / "ds")).exit_code == 0
    doc = yaml.safe_load((tmp_path / "ds" / "dataset.yaml").read_text())
    assert doc["title"] == "Texas AI campuses"


def test_recording_other_packs_rebuilds_the_views(store):
    # nothing new decided, so only the change of packs says the views are stale
    from analects.core.config import graph_schema
    assert analects("init", "--pack", "politician-uk@0.1").exit_code == 0
    views.ensure(store, graph_schema(store.path))
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    views.ensure(store, graph_schema(store.path))
    names = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    assert "v_data_center" in names


def test_a_dataset_takes_no_entities_of_a_pack_it_does_not_pin(store, tmp_path):
    # the dataset was set up for politics; a collaborator who records politics
    # alone could not read a data centre, so it is not exported into it
    from analects.core.config import graph_schema
    assert analects("init", "--pack", "politician-uk@0.1").exit_code == 0
    ds = tmp_path / "ds"
    assert analects("dataset", "init", str(ds)).exit_code == 0
    assert analects("init", "--pack", "politician-uk@0.1", "--pack", "datacenter@0.1").exit_code == 0
    held_sites(store, graph_schema(store.path), n=1)
    out = analects("bundle", "export", "--dataset", str(ds))
    assert out.exit_code == 1, out.output
    assert "data_center (datacenter@0.1)" in out.output and "dataset.yaml" in out.output
    assert not (ds / "bundles").exists() or not any((ds / "bundles").rglob("rows.jsonl"))


def test_a_graph_can_move_off_a_pack_that_is_no_longer_installed(store, tmp_path, monkeypatch):
    # init records the packs it is given, without first loading the old ones
    import shutil
    from analects.core.config import builtin_packs
    mine = tmp_path / "packs"
    shutil.copytree(builtin_packs(), mine)
    monkeypatch.setenv("ANALECTS_PACKS", str(mine))
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    shutil.rmtree(mine / "datacenter@0.1")
    out = analects("init", "--pack", "politician-uk@0.1")
    assert out.exit_code == 0, out.output
    assert "datacenter@0.1:" not in analects("schema", "show").output


def test_a_dataset_takes_entities_of_the_packs_its_pins_import(store, tmp_path):
    # pinning datacenter brings _shared with it, so every collaborator loads
    # organisations
    from analects.core.config import graph_schema
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    ds = tmp_path / "ds"
    assert analects("dataset", "init", str(ds)).exit_code == 0
    doc = yaml.safe_load((ds / "dataset.yaml").read_text())
    (ds / "dataset.yaml").write_text(yaml.safe_dump({**doc, "packs": ["datacenter@0.1"]}))
    schema = graph_schema(store.path)
    e, _, _ = add_event(store, schema.source_types, url="https://kilbrae.example/a",
                        source_type="press_release", locator="p.1", quote=TEXT, text=TEXT,
                        published_at="2026-09-01")
    add_entity(store, schema, type_name="organisation",
               fields={"name": "Kilbrae Compute", "type": "company"},
               from_event=e.id, rejected_candidates="none")
    out = analects("bundle", "export", "--dataset", str(ds))
    assert out.exit_code == 0, out.output


def test_a_broken_pack_stops_only_the_graphs_that_use_it(store, tmp_path, monkeypatch):
    # a pack half rewritten: a graph that has moved off it still loads, and
    # can move off it in the first place
    import shutil
    from analects.core.config import builtin_packs
    mine = tmp_path / "packs"
    shutil.copytree(builtin_packs(), mine)
    monkeypatch.setenv("ANALECTS_PACKS", str(mine))
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    (mine / "datacenter@0.1" / "pack.yaml").write_text("pack: datacenter\nversion: [half\n")
    out = analects("init", "--pack", "politician-uk@0.1")
    assert out.exit_code == 0, out.output
    shown = analects("schema", "show")
    assert shown.exit_code == 0 and "politician-uk@0.1:" in shown.output, shown.output


def test_a_packs_folder_without_packs_does_not_move_the_graph(
        packs_dir, tmp_path, monkeypatch):
    # A folder called packs/ that holds no pack, such as one of CSVs, is not a
    # project's packs: init keeps the graph where it was run.
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "prices.csv").write_text("year,price\n2026,3\n")
    here = tmp_path / "work"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.delenv("ANALECTS_DB", raising=False)
    monkeypatch.setenv("ANALECTS_CONFIG", str(tmp_path / "analects.yaml"))
    monkeypatch.setenv("ANALECTS_AS", "tester")
    assert analects("init").exit_code == 0
    assert (here / "graph.db").is_file()
    assert not (tmp_path / "graph.db").exists()
