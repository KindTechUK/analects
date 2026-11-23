"""Slice 24: coordination — shared scopes, the sweep log, leases, what a writer
had not seen, and who contributed what (D47l–p).

The scene is slice 23's: `tester` maintains the dataset, `ada` is a researcher
with her own graph and key, `tester/tdlr` an agent allowed in one scope. Here
they work one scope together. Invented names throughout (D29b).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.bundles import (BundleError, _manifests, dataset_init, export, keep_local,
                             pull, rebuild)
from analects.core.config import load_config
from analects.core.contributors import agent_set
from analects.core.brief import build_brief, render_brief
from analects.core.log import build_log, render_log
from analects.core.notes import latest_truth, set_truth
from analects.core.scopes import (channel_add, channels, live_lease, render_sweep_plan, scope_add,
                            scope_share, sweep_claim, sweep_plan, sweep_record, sweep_release)
from analects.core.store import SCHEMA_VERSION, Store, open_store
from analects.core.verify import verify
from analects.core.who import whoami
from analects.core.writes import WriteError, merge
from analects.mcp.server import handle_read, handle_write
from tests.unit.test_contrib import Person, press_claim, scene       # noqa: F401
from tests.unit.test_scopes import PAGE, world                       # noqa: F401

SCOPE = "kilbrae-us"


def define(store, schema, org):
    scope_add(store, schema, SCOPE, type_name="data_center", anchor=org,
              anchor_edges=["developer", "operator"], where=["country=US"],
              criteria="US campuses Kilbrae develops or operates")
    channel_add(store, SCOPE, "newsroom", kind="newsroom", how="https://kilbrae.example/news",
                cadence_days=14)
    channel_add(store, SCOPE, "county-records", kind="register", cadence_days=30)
    channel_add(store, SCOPE, "private-list", kind="list", local_only=True,
                note="a list shared with us in confidence")


def scope_file(ds: Path) -> dict:
    return yaml.safe_load((ds / "scopes" / f"{SCOPE}.yaml").read_text())


@pytest.fixture
def shared(scene, schema):
    """The maintainer defines the scope, shares it and publishes."""
    with scene["tester"] as t:
        define(t, schema, scene["org"])
        scope_share(t, schema, SCOPE, scene["ds"])
        export(t, schema, scene["ds"])
    agent_set(scene["ds"], "ada/press", scopes=[SCOPE])
    return scene


def ada_sweeps(scene, schema, **extra):
    """Ada's press agent sweeps the county records and finds a new site."""
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
        out = sweep_record(a, schema, SCOPE, {
            "researcher": "press",
            "checked": [{"channel": "county-records", "note": "agendas to September"}],
            "candidates": [{"name": "Juniper Ridge", "channel": "county-records",
                            "fields": {"country": "US", "region": "TX"}}], **extra})
        export(a, schema, scene["ds"])
    return out


# ------------------------------------------------------------ shared scopes


def test_sharing_writes_the_definition_and_keeps_local_channels_home(shared):
    doc = scope_file(shared["ds"])
    assert doc["name"] == SCOPE and doc["anchor"] == shared["org"]
    assert doc["criteria"] == "US campuses Kilbrae develops or operates"
    assert [c["name"] for c in doc["channels"]] == ["county-records", "newsroom"]
    assert "confidence" not in (shared["ds"] / "scopes" / f"{SCOPE}.yaml").read_text()


def test_sharing_refuses_a_private_term_and_a_kept_local_anchor(scene, schema):
    with scene["tester"] as t:
        define(t, schema, scene["org"])
        with pytest.raises(ValueError, match="private"):
            scope_share(t, schema, SCOPE, scene["ds"], terms=["Kilbrae develops"])
        keep_local(t, [scene["org"]], "the developer is confidential")
        with pytest.raises(ValueError, match="kept local"):
            scope_share(t, schema, SCOPE, scene["ds"])
    assert not (scene["ds"] / "scopes").exists()


def test_a_shared_scope_changes_its_file_too(shared, schema, monkeypatch):
    monkeypatch.setenv("ANALECTS_DATASET", str(shared["ds"]))
    with shared["tester"] as t:
        channel_add(t, SCOPE, "tax-abatements", kind="register")
        channel_add(t, SCOPE, "another-secret", kind="list", local_only=True)
    names = [c["name"] for c in scope_file(shared["ds"])["channels"]]
    assert "tax-abatements" in names and "another-secret" not in names


def test_pull_takes_the_scope_and_leaves_your_local_channels(shared, schema):
    with shared["ada"] as a:
        r = pull(a, schema, shared["ds"], git=False)
        assert [x["scope"] for x in r["scopes"]] == [SCOPE]
        channel_add(a, SCOPE, "my-notes", kind="list", local_only=True)
    doc = scope_file(shared["ds"])
    doc["channels"] = [c for c in doc["channels"] if c["name"] != "newsroom"]
    (shared["ds"] / "scopes" / f"{SCOPE}.yaml").write_text(yaml.safe_dump(doc))
    with shared["ada"] as a:
        r = pull(a, schema, shared["ds"], git=False)
        assert r["scopes"][0]["dropped_channels"] == 1
        assert {c["name"] for c in channels(a, SCOPE)} == {"county-records", "my-notes"}


def test_a_rebuild_has_the_scope(shared, schema, tmp_path):
    r = rebuild(shared["ds"], tmp_path / "fresh.db", schema)
    assert r["scopes"] == [SCOPE] and not r["scope_problems"]
    fresh = open_store(tmp_path / "fresh.db")
    assert [c["name"] for c in channels(fresh, SCOPE)] == ["county-records", "newsroom"]
    fresh.close()


# ------------------------------------------------------------ the sweep log


def test_a_sweep_travels_in_its_researchers_signed_bundle(shared, schema):
    ada_sweeps(shared, schema)
    [(d, m)] = [(d, m) for d, m in _manifests(shared["ds"])
                if (m.get("changeset") or {}).get("agent") == "press"]
    assert m["changeset"]["scope"] == SCOPE and (d / "manifest.json.sig").exists()
    assert {"sweeps": 1, "candidates": 1} == {k: v for k, v in m["counts"].items()
                                              if k in ("sweeps", "candidates")}
    assert verify(shared["ds"], schema, ids=[m["id"]])["ok"]
    with shared["tester"] as t:
        pull(t, schema, shared["ds"], git=False)
        ch = {c["name"]: c for c in channels(t, SCOPE)}
        assert ch["county-records"]["last_by"] == "ada/press"
        plan = sweep_plan(t, schema, SCOPE)
        assert [c["name"] for c in plan["open_candidates"]] == ["Juniper Ridge"]
        # the maintainer's own sweep does not rediscover it
        again = sweep_record(t, schema, SCOPE, {
            "checked": [{"channel": "newsroom"}],
            "candidates": [{"name": "Juniper Ridge", "channel": "newsroom"}]})
        assert again["candidates"][0]["seen_before"]


def test_a_sweep_over_local_and_shared_channels_is_two_records(shared, schema):
    with shared["tester"] as t:
        out = sweep_record(t, schema, SCOPE, {
            "checked": [{"channel": "newsroom"}, {"channel": "private-list"}],
            "candidates": [{"name": "Quiet Hollow", "channel": "private-list"}]})
        rows = t.query("SELECT * FROM sweeps WHERE changeset_id=? ORDER BY local_only",
                       (out["changeset"],))
        assert [(json.loads(r.checked)[0]["channel"], r.local_only) for r in rows] == \
            [("newsroom", 0), ("private-list", 1)]
        written = export(t, schema, shared["ds"])["written"]
    [bundle] = [b for b in written if b["changeset"] == out["changeset"]]
    [(d, m)] = [(d, m) for d, m in _manifests(shared["ds"]) if m["id"] == bundle["id"]]
    text = (d / "rows.jsonl").read_text()
    assert "private-list" not in text and "Quiet Hollow" not in text
    assert bundle["kept_local"] == 2             # the local sweep and what it found


def test_an_unshared_scopes_sweep_stays_home(scene, schema):
    with scene["tester"] as t:
        define(t, schema, scene["org"])
        sweep_record(t, schema, SCOPE, {"checked": [{"channel": "newsroom"}]})
        r = export(t, schema, scene["ds"])
    assert any("not shared" in s["why"] for s in r["skipped"])
    assert not any(m["counts"].get("sweeps") for _, m in _manifests(scene["ds"]))


def test_sharing_later_carries_the_history(scene, schema):
    with scene["tester"] as t:
        define(t, schema, scene["org"])
        sweep_record(t, schema, SCOPE, {
            "checked": [{"channel": "newsroom"}],
            "candidates": [{"name": "Juniper Ridge", "channel": "newsroom"}]})
        sweep_record(t, schema, SCOPE, {"checked": [{"channel": "county-records"}]})
        # the first as a schema-8 graph recorded it: in no changeset at all
        first = t.query("SELECT changeset_id FROM sweeps ORDER BY created_at")[0].changeset_id
        for table in ("sweeps", "candidates", "dispositions"):
            t.db.execute(f"UPDATE {table} SET changeset_id=NULL WHERE changeset_id=?",
                         (first,))
        t.db.execute("DELETE FROM changesets WHERE id=?", (first,))
        t.db.commit()
        export(t, schema, scene["ds"])
        out = scope_share(t, schema, SCOPE, scene["ds"])
        assert out["history"] == {"sweeps": 1, "candidates": 1, "dispositions": 0}
        export(t, schema, scene["ds"])
    assert sum(m["counts"].get("sweeps", 0) for _, m in _manifests(scene["ds"])) == 2


# ------------------------------------------------------------------ verify


def test_verify_fails_a_sweep_of_a_scope_the_dataset_does_not_share(shared, schema):
    ada_sweeps(shared, schema)
    (shared["ds"] / "scopes" / f"{SCOPE}.yaml").unlink()
    r = verify(shared["ds"], schema)
    errors = [e for b in r["bundles"] for e in b["errors"]]
    assert not r["ok"] and any("does not share" in e for e in errors)


def test_verify_fails_an_agent_sweeping_outside_its_scopes(shared, schema):
    with shared["tester"] as t:
        scope_add(t, schema, "elsewhere", type_name="data_center", where=["region=WY"])
        channel_add(t, "elsewhere", "newsroom", kind="newsroom")
        scope_share(t, schema, "elsewhere", shared["ds"])
        export(t, schema, shared["ds"])
    with shared["ada"] as a:
        pull(a, schema, shared["ds"], git=False)
        sweep_record(a, schema, "elsewhere", {"researcher": "press",
                                              "checked": [{"channel": "newsroom"}]})
        export(a, schema, shared["ds"])
    r = verify(shared["ds"], schema)
    errors = [e for b in r["bundles"] for e in b["errors"]]
    assert any("ada/press may work in kilbrae-us, not in scope 'elsewhere'" in e
               for e in errors)


def test_verify_fails_a_scope_file_that_names_what_the_packs_do_not(shared, schema):
    f = shared["ds"] / "scopes" / f"{SCOPE}.yaml"
    doc = yaml.safe_load(f.read_text())
    doc["type"] = "spaceport"
    doc["channels"].append({"name": "rumours", "kind": "gossip"})
    f.write_text(yaml.safe_dump(doc))
    r = verify(shared["ds"], schema)
    [sc] = r["scopes"]
    assert not r["ok"] and any("spaceport" in e for e in sc["errors"]) \
        and any("gossip" not in e and "kind must be" in e for e in sc["errors"])


# ------------------------------------------------------------------ leases


def test_a_claim_refuses_every_other_even_the_same_persons(shared, schema):
    with shared["tester"] as t:
        lease = sweep_claim(t, schema, SCOPE, "newsroom")
        assert lease["by"] == "tester/newsroom"
        with pytest.raises(WriteError, match="being swept by tester/newsroom"):
            sweep_claim(t, schema, SCOPE, "newsroom")
        renewed = sweep_claim(t, schema, SCOPE, "newsroom", lease=lease["id"], hours=8)
        assert renewed["renewed"] and renewed["until"] > lease["until"]
        plan = {c["name"]: c for c in sweep_plan(t, schema, SCOPE)["channels"]}
        assert plan["newsroom"]["claimed_by"] == "tester/newsroom"
        assert not plan["newsroom"]["available"] and plan["county-records"]["available"]
        assert "claimed by tester/newsroom" in render_sweep_plan(sweep_plan(t, schema, SCOPE))


def test_a_claim_runs_out(shared, schema, monkeypatch):
    with shared["tester"] as t:
        monkeypatch.setenv("ANALECTS_NOW", "2026-09-23T09:00:00+00:00")
        sweep_claim(t, schema, SCOPE, "newsroom", hours=2)
        monkeypatch.setenv("ANALECTS_NOW", "2026-09-23T11:30:00+00:00")
        assert live_lease(t, SCOPE, "newsroom") is None
        assert sweep_claim(t, schema, SCOPE, "newsroom")["by"] == "tester/newsroom"


def test_recording_the_sweep_gives_the_claim_back(shared, schema):
    with shared["tester"] as t:
        sweep_claim(t, schema, SCOPE, "newsroom")
        out = sweep_record(t, schema, SCOPE, {"researcher": "newsroom",
                                              "checked": [{"channel": "newsroom"}]})
        assert out["released"] == ["newsroom"] and live_lease(t, SCOPE, "newsroom") is None


def test_another_researchers_claim_is_released_only_by_its_id(shared, schema):
    with shared["tester"] as t:
        lease = sweep_claim(t, schema, SCOPE, "newsroom", researcher="press")
        with pytest.raises(WriteError, match="pass --lease"):
            sweep_release(t, SCOPE, "newsroom")
        out = sweep_record(t, schema, SCOPE, {"checked": [{"channel": "newsroom"}]})
        assert "may now overlap" in out["warnings"][0]
        assert sweep_release(t, SCOPE, "newsroom", lease=lease["id"])["released"]


def test_claim_and_brief_in_one_step_on_every_surface(shared, schema):
    r = handle_write("sweep_claim", scope=SCOPE, channel="newsroom", brief=True)
    assert r["ok"] and r["lease"]["by"].endswith("/newsroom"), r
    assert "claimed for" in r["text"]
    again = CliRunner().invoke(app, ["sweep", "claim", SCOPE, "newsroom"])
    assert again.exit_code != 0 and "being swept" in again.output
    listed = CliRunner().invoke(app, ["sweep", "brief", SCOPE, "--due", "--claim"])
    assert listed.exit_code == 0 and "county-records" in listed.output \
        and "Sweep one channel of the scope kilbrae-us: newsroom" not in listed.output


# ------------------------------------------------------- what had not been seen


def bea(scene, schema, monkeypatch, tmp_path):
    """A second maintainer, whose merged claim lands upstream."""
    from analects.core.contributors import contributor_add
    person = Person(tmp_path, "bea", monkeypatch)
    contributor_add(scene["ds"], "bea", "maintainer", person.key["public"])
    with person as b:
        pull(b, schema, scene["ds"], git=False)
        c = press_claim(b, schema, scene["sites"]["Alder"])
        merge(b, all_=True, schema=schema, policy="auto", actor="user")
        export(b, schema, scene["ds"])
    return c


def test_a_truth_says_which_claims_its_writer_had_not_seen(scene, schema, monkeypatch,
                                                           tmp_path):
    alder = scene["sites"]["Alder"]
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
        set_truth(a, entity_id=alder, text="Alder is Kilbrae's first Texas campus.")
        merge(a, all_=True, schema=schema, policy="auto", actor="user")
        assert latest_truth(a, alder).unseen == []
    bea(scene, schema, monkeypatch, tmp_path)
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
        truth = latest_truth(a, alder)
        assert [(u["by"], u["claims"]) for u in truth.unseen] == [("bea", 1)]
        text = render_brief(build_brief(a, schema, alder), schema)
        assert "its writer had not seen 1 claim(s) now held: bea's cs_" in text
        # her own bundle, pulled back, is not news to her
        export(a, schema, scene["ds"])
        pull(a, schema, scene["ds"], git=False)
        assert [u["by"] for u in latest_truth(a, alder).unseen] == ["bea"]


def test_a_truth_that_arrived_is_judged_by_what_its_graph_had(scene, schema, monkeypatch,
                                                              tmp_path):
    alder = scene["sites"]["Alder"]
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
        set_truth(a, entity_id=alder, text="Alder is Kilbrae's first Texas campus.")
    bea(scene, schema, monkeypatch, tmp_path)
    with scene["ada"] as a:
        export(a, schema, scene["ds"])                 # built on the world, not on bea's
    with scene["tester"] as t:
        pull(t, schema, scene["ds"], git=False)
        merge(t, all_=True, schema=schema, policy="auto", actor="user",
              confirm=["truth"])
        truth = latest_truth(t, alder)
        assert truth.text.startswith("Alder is") and [u["by"] for u in truth.unseen] == ["bea"]


# --------------------------------------------------------------------- log


def test_the_log_says_who_did_what(shared, schema):
    ada_sweeps(shared, schema)
    with shared["tester"] as t:
        pull(t, schema, shared["ds"], git=False)
        sweep_claim(t, schema, SCOPE, "newsroom")
        log = build_log(t)
        people = {p["handle"]: p for p in log["contributors"]}
        press = people["ada"]["agents"]["press"]
        assert press["sweeps"] == 1 and press["candidates"] == {"open": 1}
        assert people["tester"]["agents"]["newsroom"]["sweeping"][0]["channel"] == \
            f"{SCOPE}/newsroom"
        only = build_log(t, by="ada")
        assert [p["handle"] for p in only["contributors"]] == ["ada"]
        text = render_log(build_log(t, scope=SCOPE))
        assert "ada/press" in text and f"{SCOPE}/county-records" in text
    r = handle_read("log", staged_by="ada/press")
    assert r["ok"] and "ada/press" in r["text"]
    out = CliRunner().invoke(app, ["log", "--scope", SCOPE])
    assert out.exit_code == 0 and "sweeping kilbrae-us/newsroom now" in out.output


# --------------------------------------------------------------- migration


def test_a_schema_8_graph_gains_the_log_columns_and_leases(store, schema, world):
    path = store.path
    store.db.execute("DROP TABLE leases")
    for table, col in (("sweeps", "changeset_id"), ("sweeps", "local_only"),
                       ("candidates", "changeset_id"), ("dispositions", "changeset_id"),
                       ("watchlists", "shared"), ("bundles", "base")):
        store.db.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    store.db.commit()
    store.close()
    again = Store(path)
    assert again.db.execute("SELECT value FROM meta WHERE key='schema_version'"
                            ).fetchone()[0] == str(SCHEMA_VERSION)
    cols = {r["name"] for r in again.db.execute("PRAGMA table_info(sweeps)")}
    assert {"changeset_id", "local_only"} <= cols
    assert again.db.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0
    again.close()


def test_a_brief_can_name_a_listed_agent_as_its_researcher(shared, schema):
    with shared["ada"] as a:
        pull(a, schema, shared["ds"], git=False)
        from analects.core.scopes import sweep_brief
        brief = sweep_brief(a, schema, SCOPE, "newsroom", claim=True, researcher="press")
        assert brief["lease"]["by"] == "ada/press"
        assert brief["results_shape"]["researcher"] == "press"
