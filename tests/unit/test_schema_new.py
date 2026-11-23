"""D68b: `analects schema new` starts a pack for a domain analects does not ship, in the
project's own `packs/`, which adds to the packs analects ships rather than replacing them.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from analects.cli.main import app


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A fresh project folder, with nothing pointing analects at any packs."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANALECTS_PACKS", raising=False)
    monkeypatch.setenv("ANALECTS_DB", str(tmp_path / "graph.db"))
    monkeypatch.setenv("ANALECTS_CONFIG", str(tmp_path / "analects.yaml"))
    monkeypatch.setenv("ANALECTS_AS", "tester")
    return tmp_path


def analects(*args):
    return CliRunner().invoke(app, list(args))


def test_a_new_pack_is_written_and_passes_its_own_test(project):
    out = analects("schema", "new", "birds", "--type", "colony")
    assert out.exit_code == 0, out.output
    assert (project / "packs" / "birds@0.1" / "pack.yaml").is_file()
    tested = analects("schema", "test")
    assert tested.exit_code == 0, tested.output
    shown = analects("schema", "show", "colony")
    assert shown.exit_code == 0 and "colony  [birds@0.1]" in shown.output


def test_a_pack_that_exists_is_not_written_over(project):
    assert analects("schema", "new", "birds", "--type", "colony").exit_code == 0
    again = analects("schema", "new", "birds", "--type", "roost")
    assert again.exit_code == 1 and "birds@0.1" in again.output


def test_a_projects_packs_add_to_the_shipped_ones(project):
    assert analects("schema", "new", "birds", "--type", "colony").exit_code == 0
    shown = analects("schema", "show").output
    for ref in ("birds@0.1:", "datacenter@0.1:", "_shared@0.1:"):
        assert ref in shown


def test_a_scope_of_the_new_type_gets_the_packs_channel(project):
    # a scope need not hang off an organisation: one set by place gets the
    # pack's channel too, so its first sweep has somewhere to look
    assert analects("schema", "new", "birds", "--type", "colony").exit_code == 0
    assert analects("init", "--pack", "birds@0.1").exit_code == 0
    assert analects("scope", "add", "scottish-colonies", "--type", "colony",
              "--criteria", "every colony on the coast", "--where", "country=GB").exit_code == 0
    out = analects("scope", "channel", "from-pack", "scottish-colonies")
    assert out.exit_code == 0 and "1 channel(s) from the pack" in out.output, out.output


def test_a_new_pack_can_be_recorded_when_another_pack_has_its_type_name(project):
    # politician-uk has a `person` too: recording birds alone never loads both
    assert analects("schema", "new", "birds", "--type", "person").exit_code == 0
    out = analects("init", "--pack", "birds@0.1")
    assert out.exit_code == 0, out.output
    assert "person  [birds@0.1]" in analects("schema", "show", "person").output


def test_a_name_yaml_reads_as_true_or_false_still_makes_a_working_pack(project):
    # `no` and `on` are booleans to YAML unless quoted
    out = analects("schema", "new", "no", "--type", "on",
             "--about", "Colonies on the coast,\nwith a second line.")
    assert out.exit_code == 0, out.output
    tested = analects("schema", "test")
    assert tested.exit_code == 0, tested.output
    assert "on  [no@0.1]" in analects("schema", "show", "on").output


def test_a_packs_folder_without_shared_is_refused_before_anything_is_written(
        project, monkeypatch):
    # $ANALECTS_PACKS is then the only folder read, and every new pack imports _shared
    mine = project / "mine"
    mine.mkdir()
    monkeypatch.setenv("ANALECTS_PACKS", str(mine))
    out = analects("schema", "new", "birds", "--type", "colony")
    assert out.exit_code == 1 and "_shared@0.1" in out.output
    assert list(mine.iterdir()) == []


def test_schema_test_checks_the_projects_packs_with_what_they_import(project):
    # a project's `person` is its own business: the shipped politics pack's
    # `person` is never loaded beside it, so the test does not load it either
    assert analects("schema", "new", "birds", "--type", "person").exit_code == 0
    tested = analects("schema", "test")
    assert tested.exit_code == 0, tested.output
    assert "_shared@0.1, birds@0.1" in tested.output
    assert "politician-uk" not in tested.output


def _hold_a_data_center(project):
    """One data_center written with the shipped datacenter pack."""
    from analects.core.config import builtin_packs
    from analects.core.store import open_store
    from analects.packs.loader import load_schema
    from tests.unit.test_graph_packs import held_sites
    store = open_store(project / "graph.db")
    held_sites(store, load_schema(builtin_packs()), n=1)
    store.close()


def test_a_new_pack_with_a_held_type_name_cannot_take_over_its_entities(project):
    # the graph's data centres were written with datacenter@0.1; a project pack
    # that also says `data_center` would read them with the wrong properties
    from analects.core.config import recorded_packs
    _hold_a_data_center(project)
    assert analects("schema", "new", "mysites", "--type", "data_center").exit_code == 0
    out = analects("init", "--pack", "mysites@0.1")
    assert out.exit_code == 1 and "data_center (datacenter@0.1)" in out.output, out.output
    assert recorded_packs(project / "graph.db") is None
    # the same once the graph has recorded the pack its data centres came from
    assert analects("init", "--pack", "datacenter@0.1").exit_code == 0
    out = analects("init", "--pack", "mysites@0.1")
    assert out.exit_code == 1 and "data_center (datacenter@0.1)" in out.output, out.output


def test_a_type_name_the_shared_pack_declares_is_refused(project):
    # every new pack imports _shared, which already has these
    for taken in ("organisation", "person_base"):
        out = analects("schema", "new", "contacts", "--type", taken)
        assert out.exit_code == 1 and "_shared@0.1" in out.output, out.output
    assert not (project / "packs" / "contacts@0.1").exists()


def test_a_dataset_is_checked_against_the_packs_it_pins(project):
    # the dataset pins birds, whose `person` would clash with the politics pack's
    from analects.mcp.server import handle_read, handle_write
    assert analects("schema", "new", "birds", "--type", "person").exit_code == 0
    assert analects("init", "--pack", "birds@0.1").exit_code == 0
    ds = project / "ds"
    assert analects("dataset", "init", str(ds)).exit_code == 0
    for args in (("dataset", "show", "--dataset", str(ds)),
                 ("bundle", "verify", "--dataset", str(ds)),
                 ("rebuild", str(ds), "--into", str(project / "cli.db"))):
        out = analects(*args)
        assert out.exit_code == 0, (args, out.output)
    checked = handle_read("verify", dataset=str(ds))
    assert checked.get("verified"), checked
    assert handle_read("dataset", dataset=str(ds))["ok"]
    r = handle_write("rebuild", dataset=str(ds), into=str(project / "mcp.db"))
    assert r["ok"], r


def test_mcp_reads_a_dataset_whatever_its_own_graph_loads(project, monkeypatch):
    # the server's graph records nothing, so it would load birds' `person` beside
    # the politics pack's; a dataset pinned to birds is still read and rebuilt
    from analects.mcp.server import handle_read, handle_write
    assert analects("schema", "new", "birds", "--type", "person").exit_code == 0
    assert analects("init", "--pack", "birds@0.1").exit_code == 0
    ds = project / "ds"
    assert analects("dataset", "init", str(ds)).exit_code == 0
    monkeypatch.setenv("ANALECTS_DB", str(project / "unrecorded.db"))
    checked = handle_read("verify", dataset=str(ds))
    assert checked.get("verified"), checked
    shown = handle_read("dataset", dataset=str(ds))
    assert shown["ok"], shown
    r = handle_write("rebuild", dataset=str(ds), into=str(project / "mcp.db"))
    assert r["ok"], r
