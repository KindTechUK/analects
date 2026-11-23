"""Slice 22: the log — changesets as bundles, and a graph rebuilt from them (D47c-e).

The round trip over every golden session is `test_roundtrip.py`. These are the
rules around it: what export writes and when, what rebuild refuses, which page
texts travel, and that a dataset's settings are everyone's.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.bundles import (BundleError, bundle_list, dataset_info, dataset_init,
                             export, keep_local, rebuild, shareable)
from analects.core.config import load_config
from analects.core.scopes import channel_add, sweep_record
from analects.core.sources import add_event, audit_sources, render_audit
from analects.core.store import open_store
from analects.core.trace import render_trace, trace
from analects.core.who import whoami
from analects.core.writes import add_claim, merge
from analects.mcp.server import handle_read, handle_write
from tests.unit.test_scopes import PAGE, kilbrae, world          # noqa: F401

PRESS = "LOMA COUNTY — The campus will reach 240 MW, the county was told on Tuesday."
RECORD = "Planning record 26/0412. Alder Campus. Decision: approved with conditions."


@pytest.fixture
def ds(tmp_path, schema, store):
    path = tmp_path / "dataset"
    dataset_init(path, schema, load_config())
    return path


def stage_press(store, schema, entity, value="240", quote="The campus will reach 240 MW"):
    ev, _, _ = add_event(store, schema.source_types, url="https://loma-press.example/a",
                         source_type="reporting", locator="para. 1", quote=quote,
                         text=PRESS, published_at="2026-09-20")
    return add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw=value,
                     from_event=ev.id, kind="projection").id


def stage_record(store, schema, entity):
    ev, _, _ = add_event(store, schema.source_types, url="https://planning.loma.gov/26-0412",
                         source_type="official_record", locator="decision",
                         quote="Decision: approved with conditions.", text=RECORD)
    return add_claim(store, schema, entity_id=entity, prop="status", raw="permitted",
                     from_event=ev.id).id


# ------------------------------------------------------------------ export


def test_export_writes_a_bundle_per_changeset_and_nothing_twice(store, schema, world, ds):
    _, sites, _ = world
    stage_press(store, schema, sites["Alder"])
    first = export(store, schema, ds)
    assert {b["kind"] for b in first["written"]} == {"changeset"}
    assert len(first["written"]) == 2           # the world's setup, and the press claim
    assert export(store, schema, ds)["written"] == []


def test_exporting_seals_and_the_next_write_opens_a_new_changeset(store, schema, world, ds):
    _, sites, _ = world
    c = stage_press(store, schema, sites["Alder"])
    cs = store.find_staged(c)[1].changeset_id
    result = export(store, schema, ds)
    assert cs in result["sealed"] and store.get("changesets", cs).status == "sealed"
    later = stage_press(store, schema, sites["Birch"], "100",
                        "the county was told on Tuesday")
    assert store.find_staged(later)[1].changeset_id != cs


def test_a_decision_after_export_travels_as_a_decisions_bundle(
        store, schema, world, ds, tmp_path):
    _, sites, _ = world
    c = stage_press(store, schema, sites["Alder"])
    export(store, schema, ds)
    merge(store, [c], actor="user", surface="cli", why="read it")
    late = export(store, schema, ds)["written"]
    assert [b["kind"] for b in late] == ["decisions"]
    rebuild(ds, tmp_path / "r.db", schema)
    r = open_store(tmp_path / "r.db")
    assert r.get("claims", c).status == "merged"
    assert r.get("claims", c).merged_at == store.get("claims", c).merged_at
    assert r.get("changesets", store.get("claims", c).changeset_id).status == "closed"


# ----------------------------------------------------------------- rebuild


def test_rebuild_never_writes_over_a_graph_unless_told(store, schema, world, ds, tmp_path):
    export(store, schema, ds)
    target = tmp_path / "graph.db"
    target.write_text("mine")
    with pytest.raises(BundleError, match="exists"):
        rebuild(ds, target, schema)
    rebuild(ds, target, schema, force=True)
    assert (tmp_path / "graph.db.bak").read_text() == "mine"


def test_an_altered_bundle_is_refused_by_name(store, schema, world, ds, tmp_path):
    export(store, schema, ds)
    rows = next(ds.glob("bundles/**/rows.jsonl"))
    rows.write_text(rows.read_text().replace("Alder Campus", "Alder Kampus"))
    with pytest.raises(BundleError, match="has been altered"):
        rebuild(ds, tmp_path / "r.db", schema)
    assert not (tmp_path / "r.db").exists()


def test_a_dangling_reference_is_refused(store, schema, world, ds, tmp_path):
    """Export one changeset alone, citing an event another changeset staged."""
    _, sites, _ = world
    quote = "The campus will reach 240 MW"
    store.who = whoami("tester/a")
    stage_press(store, schema, sites["Alder"], "240", quote)
    store.who = whoami("tester/b")
    b = stage_press(store, schema, sites["Birch"], "100", quote)
    export(store, schema, ds, changeset=store.find_staged(b)[1].changeset_id)
    with pytest.raises(BundleError, match="refers to rows no bundle carries"):
        rebuild(ds, tmp_path / "r.db", schema)


def test_a_dataset_in_packs_not_loaded_is_refused(store, schema, world, ds, tmp_path):
    export(store, schema, ds)
    doc = yaml.safe_load((ds / "dataset.yaml").read_text())
    doc["packs"].append("datacenter@9.9")
    (ds / "dataset.yaml").write_text(yaml.safe_dump(doc))
    with pytest.raises(BundleError, match="datacenter@9.9"):
        rebuild(ds, tmp_path / "r.db", schema)


def test_two_graphs_citing_one_url_share_one_source(schema, world, ds, tmp_path, store):
    """Source ids are local: another database mints its own for the same page."""
    _, sites, _ = world
    stage_press(store, schema, sites["Alder"])
    export(store, schema, ds)
    other = open_store(tmp_path / "other.db")
    ev, _, _ = add_event(other, schema.source_types, url="https://loma-press.example/a",
                         source_type="reporting", locator="para. 2",
                         quote="the county was told on Tuesday", text=PRESS)
    other.close()
    other = open_store(tmp_path / "other.db")
    # the other graph's event has no claim; its changeset still exports
    export(other, schema, ds)
    rebuild(ds, tmp_path / "r.db", schema)
    r = open_store(tmp_path / "r.db")
    [src] = r.query("SELECT * FROM sources WHERE url='https://loma-press.example/a'")
    both = r.query("SELECT * FROM events WHERE locator IN ('para. 1', 'para. 2') "
                   "AND quote LIKE '%county was told%' OR quote LIKE '%reach 240 MW%'")
    assert len(both) == 2, "one event from each graph"
    assert {e.source_id for e in both} == {src.id}, "the second graph's event is remapped"


# ---------------------------------------------------------------- captures


def test_official_records_travel_and_press_does_not(store, schema, world, ds, tmp_path):
    rule = load_config().get("captures")
    assert shareable({"source_type": "official_record", "domain": "x.example"}, rule)
    assert shareable({"source_type": "reporting", "domain": "members-api.parliament.uk"}, rule)
    assert shareable({"source_type": "reporting", "domain": "planning.loma.gov"}, rule)
    assert not shareable({"source_type": "reporting", "domain": "loma-press.example"}, rule)

    _, sites, _ = world
    press = stage_press(store, schema, sites["Alder"])
    stage_record(store, schema, sites["Alder"])
    export(store, schema, ds)
    rebuild(ds, tmp_path / "r.db", schema)
    r = open_store(tmp_path / "r.db")
    text = render_audit(audit_sources(r))
    assert "NOT HELD HERE" in text and "loma-press.example" in text
    assert "CANNOT BE PRODUCED" not in text
    assert "planning.loma.gov" not in text.split("NOT HELD HERE")[1]
    assert "(not shared)" in render_trace(trace(r, schema, sites["Alder"], "it_power_mw"))

    # whoever has the page can fill the reading back in: the sha matches
    add_event(r, schema.source_types, url="https://loma-press.example/a",
              source_type="reporting", locator="para. 1",
              quote="The campus will reach 240 MW", text=PRESS)
    after = render_audit(audit_sources(r))
    assert "loma-press.example" not in after.split("NOT HELD HERE")[1]
    assert "kilbrae.example" in after          # a company page: still not held here
    assert r.get("claims", press) is not None


# ---------------------------------------------------------------- settings


def test_the_dataset_decides_what_is_computed(store, schema, ds, tmp_path, monkeypatch):
    (tmp_path / "analects.yaml").write_text("write_policy: auto\nscoring:\n  supersede_threshold: 0.99\n")
    doc = yaml.safe_load((ds / "dataset.yaml").read_text())
    monkeypatch.setenv("ANALECTS_DATASET", str(ds))
    cfg = load_config()
    assert cfg.get("scoring") == doc["scoring"]          # the dataset's, not mine
    assert cfg.write_policy == "auto"                    # mine: personal
    assert cfg.ignored == ("scoring",)
    assert dataset_info(ds, schema)["ignored_personal_keys"] == ["scoring"]
    assert "ignored" in CliRunner().invoke(app, ["whoami"]).output


# ----------------------------------------------------------------- privacy


def test_no_channel_or_candidate_ever_leaves(store, schema, world, ds):
    org, sites, _ = world
    kilbrae(store, schema, org)
    channel_add(store, "kilbrae-sites", "private-list", kind="list", how="SECRET-HOW",
                local_only=True, note="SECRET-NOTE")
    sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": "private-list", "note": "SECRET-SWEEP"}],
        "candidates": [{"name": "SECRET-SITE", "channel": "private-list"}]})
    stage_press(store, schema, sites["Alder"])
    export(store, schema, ds)
    blob = "".join(p.read_text(errors="ignore") for p in ds.rglob("*") if p.is_file()
                   and p.suffix in (".jsonl", ".json", ".yaml"))
    assert "SECRET" not in blob and "private-list" not in blob


# ---------------------------------------------------------------- surfaces


def test_cli_mcp_and_core_agree(store, schema, world, ds, tmp_path):
    _, sites, _ = world
    stage_press(store, schema, sites["Alder"])
    runner = CliRunner()
    out = runner.invoke(app, ["bundle", "export", "--dataset", str(ds), "--json"])
    assert out.exit_code == 0, out.output
    cli = json.loads(runner.invoke(app, ["bundle", "list", "--dataset", str(ds),
                                         "--json"]).output)
    mcp = handle_read("bundles", dataset=str(ds))
    assert [b["id"] for b in cli] == [b["id"] for b in mcp["bundles"]] == \
        [b["id"] for b in bundle_list(ds)]
    show = runner.invoke(app, ["bundle", "show", cli[-1]["id"][:10], "--dataset", str(ds)])
    assert show.exit_code == 0 and "not shared" in show.output
    r = handle_write("rebuild", dataset=str(ds), into=str(tmp_path / "m.db"))
    assert r["ok"] and Path(r["into"]).exists()
    again = handle_write("rebuild", dataset=str(ds), into=str(tmp_path / "m.db"))
    assert not again["ok"] and "exists" in again["error"]
    cli_rebuild = runner.invoke(app, ["rebuild", str(ds), "--into", str(tmp_path / "c.db")])
    assert cli_rebuild.exit_code == 0 and "rebuilt" in cli_rebuild.output


# ------------------------------------------------------- kept local (D47f)


def test_a_private_term_refuses_the_whole_export_and_names_the_row(
        store, schema, world, ds, tmp_path):
    """Found exporting the real graph: notes written during a session mentioned a
    proprietary list the person had used only as a local channel."""
    from analects.core.notes import defer
    _, sites, _ = world
    note = defer(store, text="'Hazel Yard' is listed by the private list; nothing public "
                             "names it", reason="unsourced", entity_id=sites["Alder"]).id
    stage_press(store, schema, sites["Birch"])
    (tmp_path / "analects.yaml").write_text("private_terms: [private list]\n")
    open_before = store.db.execute("SELECT COUNT(*) FROM changesets WHERE status='open'"
                                   ).fetchone()[0]
    with pytest.raises(BundleError, match=f"deferred {note} mentions 'private list'"):
        export(store, schema, ds)
    assert not list(ds.glob("bundles/**/manifest.json")), "nothing written"
    assert store.db.execute("SELECT COUNT(*) FROM changesets WHERE status='open'"
                            ).fetchone()[0] == open_before, "nothing sealed"

    keep_local(store, [note], "names a site only a proprietary list gives")
    result = export(store, schema, ds)
    assert any(b.get("kept_local") for b in result["written"])
    blob = "".join(p.read_text() for p in ds.rglob("rows.jsonl"))
    assert "Hazel Yard" not in blob and note not in blob
    rebuild(ds, tmp_path / "r.db", schema)          # nothing left dangling


def test_keeping_an_event_local_keeps_what_rests_on_it(store, schema, world, ds, tmp_path):
    _, sites, _ = world
    c = stage_press(store, schema, sites["Alder"])
    ev = store.get("claims", c).event_id
    r = keep_local(store, [ev], "the page is a leaked draft")
    assert c in r["with_dependents"]
    export(store, schema, ds)
    rebuild(ds, tmp_path / "r.db", schema)
    rebuilt = open_store(tmp_path / "r.db")
    assert rebuilt.get("claims", c) is None and rebuilt.get("events", ev) is None


def test_keep_local_needs_a_reason_and_a_real_row(store, schema, world):
    with pytest.raises(BundleError, match="why"):
        keep_local(store, ["cl_X"], "  ")
    with pytest.raises(BundleError, match="not a row"):
        keep_local(store, ["cl_NOPE"], "because")
