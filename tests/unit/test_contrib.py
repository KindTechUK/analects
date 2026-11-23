"""Slice 23: contribution and review — who signed it, does it pass, what waits.

Real ssh keys are made in each test (ssh-keygen). The scene: `tester` is the
maintainer (the fixtures' own handle), `ada` a researcher with her own graph and
key, `tester/tdlr` an agent allowed in one scope, and a stranger nobody listed.
Invented names throughout (D29b).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.bundles import (BundleError, _manifests, dataset_init, export, keep_local,
                             pull, rebuild)
from analects.core.config import load_config
from analects.core.contributors import (Registry, agent_set, contributor_add, keys_init, sign,
                                  verify_signature)
from analects.core.policy import decide
from analects.core.sources import add_event
from analects.core.store import open_store
from analects.core.verify import verify
from analects.core.who import whoami
from analects.core.writes import add_claim, add_entity, merge
from analects.mcp.server import handle_read
from tests.unit.test_scopes import PAGE, world          # noqa: F401

PRESS = "LOMA COUNTY — The campus will reach 240 MW, the county was told on Tuesday."


class Person:
    """One contributor: a key, a analects.yaml, a graph."""

    def __init__(self, tmp: Path, handle: str, monkeypatch, store=None):
        self.handle, self.mp = handle, monkeypatch
        self.key = keys_init(tmp / f"{handle}_key", comment=handle)
        self.config = tmp / f"{handle}.yaml"
        self.config.write_text(yaml.safe_dump({"signing_key": self.key["private"]}))
        self.store = store or open_store(tmp / f"{handle}.db")

    def __enter__(self):
        self.mp.setenv("ANALECTS_CONFIG", str(self.config))
        self.store.who = whoami(self.handle)
        return self.store

    def __exit__(self, *exc):
        return False


@pytest.fixture
def scene(tmp_path, schema, store, world, monkeypatch):
    ds = tmp_path / "dataset"
    dataset_init(ds, schema, load_config())
    tester = Person(tmp_path, "tester", monkeypatch, store)
    ada = Person(tmp_path, "ada", monkeypatch)
    stranger = Person(tmp_path, "stranger", monkeypatch)
    contributor_add(ds, "tester", "maintainer", tester.key["public"])
    contributor_add(ds, "ada", "researcher", ada.key["public"])
    agent_set(ds, "tester/tdlr", scopes=["kilbrae-us"])
    doc = yaml.safe_load((ds / "contributors.yaml").read_text())
    doc["probation_rows"] = 2
    (ds / "contributors.yaml").write_text(yaml.safe_dump(doc))
    with tester as s:
        export(s, schema, ds)                 # the world, signed by its maintainer
    org, sites, _ = world
    return {"ds": ds, "tester": tester, "ada": ada, "stranger": stranger,
            "org": org, "sites": sites}


def press_claim(store, schema, entity, value="240", quote="The campus will reach 240 MW",
                locator="para. 1"):
    ev, _, _ = add_event(store, schema.source_types, url="https://loma-press.example/a",
                         source_type="reporting", locator=locator, quote=quote,
                         text=PRESS, published_at="2026-09-20")
    return add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw=value,
                     from_event=ev.id, kind="projection").id


def ada_contributes(scene, schema):
    """Ada pulls the dataset, adds a claim and a site, merges both herself, exports."""
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
        c = press_claim(a, schema, scene["sites"]["Alder"])
        ev = a.get("claims", c).event_id
        site = add_entity(a, schema, type_name="data_center",
                          fields={"name": "Hazel Yard", "country": "US", "region": "TX",
                                  "status": "announced"}, from_event=ev,
                          rejected_candidates="none").id
        merge(a, all_=True, schema=schema, policy="auto", actor="user")
        assert a.get("claims", c).status == "merged"          # in HER graph
        export(a, schema, scene["ds"])
    return c, site


def bundle_by(ds, handle):
    return [(d, m) for d, m in _manifests(ds) if m["exported_by"].startswith(handle)]


# --------------------------------------------------------------- signatures


def test_a_signature_is_checked_against_the_listed_key(scene):
    ds = scene["ds"]
    reg = Registry.load(ds)
    [(d, _)] = bundle_by(ds, "tester")
    assert verify_signature(reg, "tester", d / "manifest.json") is None
    assert "not ada's" in verify_signature(reg, "ada", d / "manifest.json")
    (d / "manifest.json").write_text((d / "manifest.json").read_text().replace("tester", "tester "))
    assert verify_signature(reg, "tester", d / "manifest.json") is not None


# ------------------------------------------------------------------ verify


def test_a_listed_contributors_signed_bundle_verifies(scene, schema):
    ada_contributes(scene, schema)
    result = verify(scene["ds"], schema)
    assert result["ok"], result


def test_an_unsigned_or_unknown_bundle_fails(scene, schema, tmp_path):
    with scene["stranger"] as s:
        pull(s, schema, scene["ds"], git=False)
        press_claim(s, schema, scene["sites"]["Alder"])
        export(s, schema, scene["ds"])
    [(d, m)] = bundle_by(scene["ds"], "stranger")
    rep = next(b for b in verify(scene["ds"], schema)["bundles"] if b["id"] == m["id"])
    assert any("not a listed contributor" in e for e in rep["errors"])
    (d / "manifest.json.sig").unlink()
    rep = next(b for b in verify(scene["ds"], schema, ids=[m["id"]])["bundles"])
    assert "signature: unsigned" in rep["errors"]


def test_an_agent_must_be_listed_unpaused_and_in_scope(scene, schema):
    with scene["tester"] as t:
        t.who = whoami("tester/press")
        press_claim(t, schema, scene["sites"]["Alder"])
        export(t, schema, scene["ds"])
    errors = [e for b in verify(scene["ds"], schema)["bundles"] for e in b["errors"]]
    assert any("tester/press is not an agent listed" in e for e in errors)

    agent_set(scene["ds"], "tester/tdlr", paused=True)
    with scene["tester"] as t:
        t.who = whoami("tester/tdlr")
        t.start_changeset("sweep", "kilbrae-us")
        press_claim(t, schema, scene["sites"]["Birch"], "100", "the county was told on Tuesday")
        export(t, schema, scene["ds"])
    errors = [e for b in verify(scene["ds"], schema)["bundles"] for e in b["errors"]]
    assert any("tester/tdlr is paused" in e for e in errors)


def test_only_a_maintainer_may_sign_decisions(scene, schema):
    c, _ = ada_contributes(scene, schema)
    with scene["ada"] as a:
        # Ada exports a staged claim, then merges it in her own graph: a decision
        # made after export, which travels as a decisions bundle signed by her
        c2 = press_claim(a, schema, scene["sites"]["Birch"], "100",
                         "the county was told on Tuesday")
        export(a, schema, scene["ds"])
        merge(a, [c2], actor="user")
        export(a, schema, scene["ds"])
    decisions = [m for _, m in bundle_by(scene["ds"], "ada") if m["kind"] == "decisions"]
    assert decisions
    rep = next(b for b in verify(scene["ds"], schema)["bundles"]
               if b["id"] == decisions[0]["id"])
    assert any("only maintainers decide" in e for e in rep["errors"])


def test_a_signed_bundle_that_lies_about_its_quote_is_caught(scene, schema, tmp_path):
    """Rows rewritten, hashes recomputed, re-signed: everything a forger can fix.
    The one thing they cannot is the shared capture the quote must be in."""
    from analects.core.sources import add_event
    with scene["tester"] as t:
        ev, _, _ = add_event(t, schema.source_types, url="https://planning.loma.gov/7",
                             source_type="official_record", locator="item 7",
                             quote="Motion carried 4-1.",
                             text="Item 7: abatement for the Alder campus. Motion carried 4-1.")
        add_claim(t, schema, entity_id=scene["sites"]["Alder"], prop="status",
                  raw="permitted", from_event=ev.id)
        export(t, schema, scene["ds"])
    d, m = [(d, m) for d, m in bundle_by(scene["ds"], "tester")
            if "planning.loma.gov" in json.dumps(m)][0]
    raw = (d / "rows.jsonl").read_text().replace("Motion carried 4-1.", "Motion carried 5-0.")
    (d / "rows.jsonl").write_text(raw)
    m["rows_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
    digest = hashlib.sha256(raw.encode() + json.dumps(m["captures"], sort_keys=True).encode())
    m["id"] = "bd_" + digest.hexdigest()[:24]
    (d / "manifest.json").write_text(json.dumps(m, indent=1, sort_keys=True) + "\n")
    sign(scene["tester"].key["private"], d / "manifest.json")
    rep = next(b for b in verify(scene["ds"], schema)["bundles"] if b["id"] == m["id"])
    assert any("in no capture the dataset shares" in e for e in rep["errors"]), rep


def test_work_built_on_an_older_dataset_is_warned_about_not_failed(scene, schema):
    with scene["ada"] as a:
        pull(a, schema, scene["ds"], git=False)
    with scene["tester"] as t:                      # lands first, on the same site
        press_claim(t, schema, scene["sites"]["Alder"], "250", "the county was told on Tuesday")
        export(t, schema, scene["ds"])
    with scene["ada"] as a:                         # still built on what she pulled
        press_claim(a, schema, scene["sites"]["Alder"])
        export(a, schema, scene["ds"])
    [(_, m)] = bundle_by(scene["ds"], "ada")
    rep = next(b for b in verify(scene["ds"], schema)["bundles"] if b["id"] == m["id"])
    assert not rep["errors"], rep
    assert any("bundle(s) since touch the same entities" in w for w in rep["warnings"])


# --------------------------------------------------------- only maintainers decide


def test_a_researchers_own_merges_arrive_staged(scene, schema, tmp_path):
    c, site = ada_contributes(scene, schema)
    with scene["tester"] as t:
        r = pull(t, schema, scene["ds"], git=False)
        assert not r["refused"]
        assert t.get("claims", c).status == "staged"
        assert t.get("entities", site).status == "staged"
        assert not t.reviews(c), "her decisions are hers, not the dataset's"
    rebuild(scene["ds"], tmp_path / "r.db", schema)
    assert open_store(tmp_path / "r.db").get("claims", c).status == "staged"


def test_pull_keeps_local_work_and_a_second_pull_does_nothing(scene, schema):
    from analects.core.notes import defer
    ada_contributes(scene, schema)
    with scene["tester"] as t:
        mine = defer(t, text="a note only I keep", reason="unsourced").id
        keep_local(t, [mine], "mine")
        unexported = press_claim(t, schema, scene["sites"]["Birch"], "100",
                                 "the county was told on Tuesday")
        first = pull(t, schema, scene["ds"], git=False)
        assert first["added"]
        assert t.get("deferred", mine) and t.get("claims", unexported).status == "staged"
        again = pull(t, schema, scene["ds"], git=False)
        assert again["pulled"] == [] and again["added"] == {}


# -------------------------------------------------------- review by contributor


def test_a_researchers_judgement_waits_even_under_auto(scene, schema, monkeypatch):
    _, site = ada_contributes(scene, schema)
    with scene["tester"] as t:
        pull(t, schema, scene["ds"], git=False)
        scene["tester"].config.write_text(yaml.safe_dump({
            "signing_key": scene["tester"].key["private"], "write_policy": "auto",
            "dataset": str(scene["ds"])}))
        verdicts = decide(t, schema, t.staged())
        assert verdicts[site].action == "confirm"
        assert any("researcher" in r for r in verdicts[site].reasons)
        claims = [v for v in verdicts.values() if v.table == "claims"]
        assert claims and all(v.action == "auto" for v in claims if not v.reasons)


def test_an_agent_serves_probation_in_its_scope(scene, schema, monkeypatch):
    monkeypatch.setenv("ANALECTS_DATASET", str(scene["ds"]))
    with scene["tester"] as t:
        t.who = whoami("tester/tdlr")
        t.start_changeset("sweep kilbrae: tdlr", "kilbrae-us")
        rows = [press_claim(t, schema, scene["sites"]["Alder"], "240"),
                press_claim(t, schema, scene["sites"]["Birch"], "100",
                            "the county was told on Tuesday")]
        t.who = whoami("tester")
        held = decide(t, schema, t.staged())
        assert "on probation in kilbrae-us (0 of 2 accepted)" in " ".join(held[rows[0]].reasons)
        merge(t, rows, actor="user", why="read them")          # a maintainer accepts two
        t.who = whoami("tester/tdlr")
        t.start_changeset("sweep kilbrae: tdlr, again", "kilbrae-us")
        later = press_claim(t, schema, scene["sites"]["Alder"], "250", "reach 240 MW, the county")
        t.who = whoami("tester")
        assert not any("probation" in r for r in decide(t, schema, t.staged())[later].reasons)


def test_no_contributor_list_changes_nothing(store, schema, world, tmp_path, monkeypatch):
    ds = tmp_path / "solo"
    dataset_init(ds, schema, load_config())
    monkeypatch.setenv("ANALECTS_DATASET", str(ds))
    _, sites, _ = world
    c = press_claim(store, schema, sites["Alder"])
    assert decide(store, schema, store.staged())[c].action == "auto"
    export(store, schema, ds)
    assert verify(ds, schema)["ok"]


# ---------------------------------------------------------------- surfaces


def test_cli_mcp_and_core_agree_on_verify(scene, schema):
    ada_contributes(scene, schema)
    runner = CliRunner()
    cli = runner.invoke(app, ["bundle", "verify", "--dataset", str(scene["ds"]), "--json"])
    assert cli.exit_code == 0, cli.output
    mcp = handle_read("verify", dataset=str(scene["ds"]))
    assert mcp["verified"] and json.loads(cli.output)["ok"]
    assert [b["id"] for b in json.loads(cli.output)["bundles"]] == \
        [b["id"] for b in mcp["bundles"]]
    with scene["stranger"] as s:
        pull(s, schema, scene["ds"], git=False)
        press_claim(s, schema, scene["sites"]["Alder"], "250", "the county was told on Tuesday")
        assert export(s, schema, scene["ds"])["written"]
    bad = runner.invoke(app, ["bundle", "verify", "--dataset", str(scene["ds"])])
    assert bad.exit_code == 1 and "FAIL" in bad.output


def test_pulling_makes_the_graph_belong_to_the_dataset(scene, schema, tmp_path, monkeypatch):
    """Found in the GitHub rehearsal: the maintainer ran every command with
    --dataset, so review never knew who was a researcher or an agent on probation."""
    ada_contributes(scene, schema)
    conf = tmp_path / "fresh.yaml"
    conf.write_text("me: tester\n")
    monkeypatch.setenv("ANALECTS_CONFIG", str(conf))
    monkeypatch.delenv("ANALECTS_DATASET", raising=False)
    out = CliRunner().invoke(app, ["pull", "--dataset", str(scene["ds"]), "--no-git"])
    assert out.exit_code == 0, out.output
    assert "now belongs to" in out.output
    assert yaml.safe_load(conf.read_text())["dataset"] == str(scene["ds"].resolve())
    review = CliRunner().invoke(app, ["review"])
    assert "ada is a researcher" in review.output
    again = CliRunner().invoke(app, ["pull", "--dataset", str(scene["ds"]), "--no-git"])
    assert "now belongs to" not in again.output
