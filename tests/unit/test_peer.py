"""Slice 28: leases held by the peer, and bundles it signs for the people it
authenticated (D51c, D51d). Invented people (D29b)."""

from __future__ import annotations

import json
import subprocess
import threading

import pytest
import yaml

from analects.core.store import open_store
from analects.core.verify import verify
from analects.core.who import Who
from analects.packs.loader import load_schema
from tests.unit.serve_fixture import Peer

TEXT = "Kilbrae Compute is building the Alder campus in Loma County, Texas."


@pytest.fixture
def peer(tmp_path, packs_dir, monkeypatch):
    p = Peer(tmp_path, packs_dir, monkeypatch)
    yield p
    p.stop()


def test_of_many_writers_exactly_one_claims(tmp_path, packs_dir, monkeypatch):
    from analects.core.scopes import take_lease
    from analects.core.writes import WriteError
    monkeypatch.setenv("ANALECTS_PACKS", str(packs_dir))
    db = tmp_path / "graph.db"
    open_store(db, wal=True).close()
    wins, losses = [], []

    def claim(n):
        store = open_store(db, wal=True)
        try:
            take_lease(store, "s", "ch", Who(f"p{n}", "a", "assisted"), hours=1)
            wins.append(n)
        except WriteError:
            losses.append(n)
        finally:
            store.close()
    threads = [threading.Thread(target=claim, args=(n,)) for n in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1 and len(losses) == 19


def site_ops(name):
    return [{"op": "event", "as": "$e", "source": f"https://k.example/{name}",
             "type": "press_release", "locator": "p.1", "quote": TEXT, "text": TEXT},
            {"op": "entity", "as": "$s", "type": "data_center", "from": "$e",
             "fields": {"name": name, "country": "US", "region": "TX",
                        "status": "construction"}, "rejected_candidates": "none"}]


def test_a_channel_claimed_through_the_peer_is_held_for_everyone(peer):
    ann, ben = peer.client("ann-gh"), peer.client("ben-gh")
    assert ann.call("write", {"op": "scope_add", "name": "tx", "type": "data_center",
                              "where": ["region=TX"], "criteria": "Texas sites"})["ok"]
    assert ann.call("write", {"op": "channel_add", "scope": "tx", "name": "news",
                              "channel_kind": "newsroom", "how": "read the news"})["ok"]
    got = ben.call("write", {"op": "sweep_claim", "scope": "tx", "channel": "news",
                             "researcher": "scout"})
    assert got["ok"] and got["lease"]["by"] == "ben/scout"
    refused = ann.call("write", {"op": "sweep_claim", "scope": "tx", "channel": "news",
                                 "researcher": "scout"})
    assert not refused["ok"] and "ben/scout" in refused["error"]
    store = open_store(peer.cfg.graph)
    row = store.db.execute("SELECT session FROM leases").fetchone()
    assert row[0]                          # the signed-in client that holds it


def test_refresh_tasks_are_leased_across_people(peer):
    ann, ben = peer.client("ann-gh"), peer.client("ben-gh")
    for name in ("Alder Campus", "Birch Campus"):
        assert ann.call("write", {"op": "ops", "ops": site_ops(name)})["ok"]
    assert ann.call("review", {"op": "merge", "all": True, "confirm": ["entity"],
                               "by": "user", "why": "fixture"})["ok"]
    first = ben.call("write", {"op": "refresh_claim", "type": "data_center",
                               "props": ["status"], "researcher": "scout"})
    assert first["ok"] and first["claimed"] == 2, first
    second = ann.call("write", {"op": "refresh_claim", "type": "data_center",
                                "props": ["status"], "researcher": "scout"})
    assert second["ok"] and second["tasks"] == 0
    assert {h["claimed_by"] for h in second["held_back"]} == {"ben/scout"}


def test_the_peer_signs_each_persons_work_and_verify_accepts_it(peer, packs_dir):
    ann, ben = peer.client("ann-gh"), peer.client("ben-gh")
    r = ben.call("write", {"op": "ops", "ops": site_ops("Alder Campus")})
    assert r["ok"], r
    assert ann.call("write", {"op": "ops", "ops": site_ops("Birch Campus")})["ok"]
    r = ann.call("write", {"op": "publish"})
    assert r["ok"], r
    sent = {s["owner"]: s for s in r["sent"]}
    assert set(sent) == {"ann", "ben"}
    ds = peer.cfg.dataset
    for owner in ("ann", "ben"):
        subprocess.run(["git", "-C", str(ds), "checkout", "-q", sent[owner]["branch"]],
                       check=True)
        report = verify(ds, load_schema(packs_dir))
        assert report["ok"], report
        manifests = [json.loads(f.read_text()) for f in ds.glob("bundles/**/manifest.json")]
        assert manifests and all(m["peer"] == "analects-host" for m in manifests)
        assert {m["exported_by"] for m in manifests} == {owner}
    subprocess.run(["git", "-C", str(ds), "checkout", "-q", "main"], check=True)
    again = ann.call("write", {"op": "publish"})
    assert again["ok"] and again["sent"] == []          # nothing sent twice


def test_a_researcher_cannot_publish(peer):
    ben = peer.client("ben-gh")
    r = ben.call("write", {"op": "publish"})
    assert not r["ok"] and "maintainers only" in r["error"]


def test_a_peer_signature_for_someone_unlisted_fails_verify(peer, packs_dir):
    ann = peer.client("ann-gh")
    assert ann.call("write", {"op": "ops", "ops": site_ops("Alder Campus")})["ok"]
    r = ann.call("write", {"op": "publish"})
    ds = peer.cfg.dataset
    subprocess.run(["git", "-C", str(ds), "checkout", "-q", r["sent"][0]["branch"]], check=True)
    f = ds / "contributors.yaml"
    doc = yaml.safe_load(f.read_text())
    del doc["contributors"]["ann"]
    f.write_text(yaml.safe_dump(doc))
    report = verify(ds, load_schema(packs_dir))
    assert not report["ok"]
    assert any("not a listed contributor" in e for b in report["bundles"] for e in b["errors"])
    doc["contributors"]["ann"] = {"role": "maintainer"}
    doc["peers"] = {}
    f.write_text(yaml.safe_dump(doc))
    report = verify(ds, load_schema(packs_dir))
    assert any("not a listed peer" in e for b in report["bundles"] for e in b["errors"])


def test_publish_pushes_a_branch_per_person_to_the_remote(peer, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    ds = peer.cfg.dataset
    subprocess.run(["git", "-C", str(ds), "remote", "add", "origin", str(remote)], check=True)
    subprocess.run(["git", "-C", str(ds), "push", "-q", "origin", "main"], check=True)
    ben = peer.client("ben-gh")
    assert ben.call("write", {"op": "ops", "ops": site_ops("Alder Campus")})["ok"]
    r = peer.client("ann-gh").call("write", {"op": "publish"})
    assert r["ok"] and [s["owner"] for s in r["sent"]] == ["ben"]
    branches = subprocess.run(["git", "-C", str(remote), "branch", "--list", "peer/*"],
                              capture_output=True, text=True, check=True).stdout
    assert r["sent"][0]["branch"] in branches
    main = subprocess.run(["git", "-C", str(remote), "ls-tree", "-r", "main", "--name-only"],
                          capture_output=True, text=True, check=True).stdout
    assert "bundles/" not in main                     # nothing lands until a maintainer merges


def test_the_cli_claims_through_the_peer_its_dataset_names(peer, tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from analects.cli.main import app
    ann = peer.client("ann-gh")
    assert ann.call("write", {"op": "scope_add", "name": "tx", "type": "data_center",
                              "where": ["region=TX"], "criteria": "Texas sites"})["ok"]
    assert ann.call("write", {"op": "channel_add", "scope": "tx", "name": "news",
                              "channel_kind": "newsroom", "how": "read the news"})["ok"]
    peer.client("ben-gh")                                  # ben signs in from his CLI
    f = peer.cfg.dataset / "dataset.yaml"
    f.write_text(f.read_text() + f"peer: {peer.url}\n")
    monkeypatch.setenv("ANALECTS_HOME", str(peer.root / "home" / "ben-gh"))
    monkeypatch.setenv("ANALECTS_DB", str(tmp_path / "bens-own.db"))
    monkeypatch.setenv("ANALECTS_DATASET", str(peer.cfg.dataset))
    out = CliRunner().invoke(app, ["sweep", "claim", "tx", "news", "--researcher", "scout"])
    assert out.exit_code == 0, out.output
    assert "claimed tx/news for ben/scout" in out.output
    refused = ann.call("write", {"op": "sweep_claim", "scope": "tx", "channel": "news"})
    assert not refused["ok"] and "ben/scout" in refused["error"]
    out = CliRunner().invoke(app, ["peer", "status"])
    assert "signed in as ben/claude" in out.output


def test_the_politician_pack_over_the_peer(peer):
    ann, ben = peer.client("ann-gh"), peer.client("ben-gh")
    text = "The Harbour Party's MPs are Ada Quill and Cara Moss."
    ops = [{"op": "event", "as": "$e", "source": "https://harbour.example/mps",
            "type": "management_statement", "locator": "p.1", "quote": text, "text": text}]
    for n, (given, surname) in enumerate((("Ada", "Quill"), ("Cara", "Moss"))):
        ops.append({"op": "entity", "as": f"$p{n}", "type": "person", "from": "$e",
                    "fields": {"name": f"{given} {surname}", "given_name": given,
                               "surname": surname, "house": "commons", "status": "sitting",
                               "party": "Harbour Party", "parliament_member_id": f"99000{n}"},
                    "rejected_candidates": "none" if n == 0 else "$p0"})
    assert ann.call("write", {"op": "ops", "ops": ops})["ok"]
    assert ann.call("review", {"op": "merge", "all": True, "confirm": ["entity"],
                               "by": "user", "why": "fixture"})["ok"]
    got = ben.call("write", {"op": "refresh_claim", "type": "person", "props": ["status"],
                             "researcher": "scout"})
    assert got["ok"] and got["claimed"] == 2, (got["held_back"], got["text"][:600])
    r = ann.call("read", {"op": "query_run", "name": "members_by_party"})
    assert r["ok"] and r["rows"] == [["Harbour Party", 2]]
    r = ann.call("read", {"op": "sql", "text": "SELECT name FROM v_person ORDER BY name"})
    assert [x[0] for x in r["rows"]] == ["Ada Quill", "Cara Moss"]
