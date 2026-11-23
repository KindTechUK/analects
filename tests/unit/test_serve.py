"""Slice 28: the hosted peer — GitHub sign-in, the token as the identity, what a
hosted call may not do (D51, D51b). Invented people (D29b)."""

from __future__ import annotations

import httpx2
import pytest
import yaml

from analects.serve.client import PeerError
from tests.unit.serve_fixture import Peer

TEXT = "Kilbrae Compute is building the Alder campus in Texas."


@pytest.fixture
def peer(tmp_path, packs_dir, monkeypatch):
    p = Peer(tmp_path, packs_dir, monkeypatch)
    yield p
    p.stop()


def test_signing_in_through_github_makes_you_your_handle(peer):
    ann = peer.client("ann-gh")
    me = ann.call("read", {"op": "whoami"})
    assert me["ok"] and me["as"] == "ann/claude" and me["handle"] == "ann"


def test_the_oauth_metadata_is_published(peer):
    meta = httpx2.get(f"{peer.url}/.well-known/oauth-authorization-server").json()
    assert meta["issuer"].rstrip("/") == peer.url
    assert meta["registration_endpoint"].endswith("/register")
    assert httpx2.get(f"{peer.url}/healthz").json()["ok"]


def test_a_login_no_contributor_lists_is_refused(peer):
    # the refusal is a page in the browser; the command line hears nothing back
    # and gives up when its wait runs out, so it need not wait long here
    with pytest.raises(Exception, match="no sign-in arrived"):
        peer.client("stranger-gh", wait=2)
    r = httpx2.get(f"{peer.url}/oauth/github/callback?code=gh-stranger-gh&state=nope")
    assert r.status_code == 403 and "expired" in r.text


def test_no_token_no_call(peer):
    r = httpx2.post(f"{peer.url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 401


def test_you_cannot_act_as_someone_else_but_may_name_your_agent(peer):
    ben = peer.client("ben-gh")
    forged = ben.call("read", {"op": "whoami", "who": "ann"})
    assert not forged["ok"] and "signed in as ben" in forged["error"]
    scout = ben.call("read", {"op": "whoami", "who": "/scout"})
    assert scout["as"] == "ben/scout"


def test_writes_and_decisions_carry_the_signed_in_handle(peer):
    ben = peer.client("ben-gh")
    r = ben.call("write", {"op": "event", "source": "https://k.example/a",
                           "type": "press_release", "locator": "p.1", "quote": TEXT,
                           "text": TEXT})
    assert r["ok"], r
    cs = ben.call("read", {"op": "changesets"})
    assert "ben/claude" in {c["by"] for c in cs["changesets"]}


def test_a_hosted_call_names_no_file_on_the_host(peer):
    ann = peer.client("ann-gh")
    for args in ({"op": "brief", "entity": "x", "db": "/etc/passwd"},
                 {"op": "sql", "text": "SELECT 1", "dataset": "/tmp"}):
        r = ann.call("read", args)
        assert not r["ok"] and "keeps its own files" in r["error"]
    r = ann.call("check", {"source": "https://x", "type": "reporting",
                           "text_file": "/etc/hosts", "mentions": []})
    assert not r["ok"] and "keeps its own files" in r["error"]


def test_host_ops_are_for_maintainers_and_rebuild_is_off(peer):
    ben = peer.client("ben-gh")
    r = ben.call("write", {"op": "pull"})
    assert not r["ok"] and "maintainers only" in r["error"]
    ann = peer.client("ann-gh")
    r = ann.call("write", {"op": "rebuild", "into": None})
    assert not r["ok"] and "not offered" in r["error"]


def test_removing_someone_from_the_dataset_signs_them_out(peer):
    ben = peer.client("ben-gh")
    assert ben.call("read", {"op": "whoami"})["ok"]
    f = peer.cfg.dataset / "contributors.yaml"
    doc = yaml.safe_load(f.read_text())
    del doc["contributors"]["ben"]
    f.write_text(yaml.safe_dump(doc))
    with pytest.raises((PermissionError, PeerError, Exception)):
        ben.call("read", {"op": "whoami"})


def test_sql_is_served_read_only(peer):
    ann = peer.client("ann-gh")
    r = ann.call("read", {"op": "sql", "text": "SELECT COUNT(*) AS n FROM claims"})
    assert r["ok"] and r["columns"] == ["n"]
    r = ann.call("read", {"op": "sql", "text": "DELETE FROM claims"})
    assert not r["ok"] and "read-only" in r["error"]
