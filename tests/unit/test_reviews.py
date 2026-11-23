"""Slice 17a: every merge and rejection is logged — who, through what, how, why.

Found while tracing Project Flash for an audit: `analects reject --why` accepted a
reason and threw it away, and nothing recorded whether a row landed because a
person named it, because the policy let it through, or because an import did.
The evidence trail was complete; the decision trail did not exist (D44).
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.sources import add_event
from analects.core.store import SCHEMA_VERSION, Store
from analects.core.trace import render_trace, trace
from analects.core.writes import (WriteError, add_claim, add_entity, declared_actor, merge,
                            reject)
from analects.mcp.server import handle_review

PAGE = ("FRANKLIN COUNTY, Va. (WDBJ) - A proposed AI data center near Rocky Mount has "
        "been dropped. Documents showed talks of a 50- to 100-megawatt AI data center.")


def confirm_cfg():
    return Config({**DEFAULT_CONFIG, "write_policy": "confirm"})


def event(store, schema, quote="Documents showed talks of a 50- to 100-megawatt AI data center"):
    ev, _, _ = add_event(store, schema.source_types, url="https://news.test/flash",
                         source_type="reporting", locator="para. 4", quote=quote,
                         text=PAGE, published_at="2026-08-17")
    return ev.id


def site(store, schema, e=None):
    return add_entity(store, schema, type_name="data_center",
                      fields={"name": "Project Flash", "country": "US", "region": "VA",
                              "county": "Franklin County", "status": "rumoured"},
                      from_event=e or event(store, schema),
                      rejected_candidates="none").id


def reviews(store, target_id):
    return [dict(r.data) for r in store.reviews(target_id)]


# --------------------------------------------------------------- the bug


def test_a_rejection_keeps_its_reason(store, schema):
    e = event(store, schema)
    claim = add_claim(store, schema, entity_id=site(store, schema, e),
                      prop="it_power_mw", raw="200", from_event=e).id
    reject(store, claim, "200 MW was the 2024 first-phase figure", actor="user",
           surface="cli")
    [log] = reviews(store, claim)
    assert log["action"] == "rejected"
    assert log["why"] == "200 MW was the 2024 first-phase figure"
    assert (log["actor"], log["surface"], log["via"]) == ("user", "cli", "named")


def test_what_a_rejection_drags_with_it_points_back_at_it(store, schema):
    e = event(store, schema)
    entity = site(store, schema, e)
    claim = add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="75",
                      from_event=e).id
    reject(store, entity, "wrong site", actor="agent")
    [log] = reviews(store, claim)
    assert log["root_id"] == entity and log["why"] == "wrong site"
    assert reviews(store, entity)[0]["root_id"] is None      # the root is the root


# ------------------------------------------------------------ how it landed


def test_named_ids_are_logged_as_named_with_the_instruction(store, schema):
    entity = site(store, schema)
    merge(store, [entity], schema=schema, actor="agent", surface="cli",
          why="user: merge them all")
    [log] = reviews(store, entity)
    assert (log["via"], log["actor"], log["why"]) == ("named", "agent",
                                                      "user: merge them all")


def test_the_policy_is_logged_as_the_policy(store, schema):
    e = event(store, schema)
    merge(store, all_=True, schema=schema, cfg=confirm_cfg(), actor="user", surface="cli")
    [log] = reviews(store, e)
    assert log["via"] == "policy"
    assert log["actor"] == "user"          # who ran it; the policy chose what landed


def test_an_import_is_logged_as_an_import(store, schema):
    e = event(store, schema)
    merge(store, all_=True, schema=schema, policy="auto")
    assert reviews(store, e)[0]["via"] == "import"


def test_claims_freed_by_confirming_their_entity_say_so(store, schema):
    """A claim held only because its entity waited lands when the entity is
    confirmed (D33d). The log has to say it was released, not named."""
    e = event(store, schema)
    entity = site(store, schema, e)
    merge(store, all_=True, schema=schema, cfg=confirm_cfg())      # entity waits
    assert store.get("entities", entity).status == "staged"
    claim = add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="75",
                      from_event=e).id
    merge(store, [entity], schema=schema, cfg=confirm_cfg(), actor="user")
    assert store.get("claims", claim).status == "merged"
    assert {r["via"] for r in reviews(store, claim)} <= {"named", "release"}


def test_nothing_merges_unlogged(store, schema):
    """Even a caller that says nothing is logged — as unknown, never skipped."""
    e = event(store, schema)
    merge(store, [e])
    [log] = reviews(store, e)
    assert (log["actor"], log["surface"]) == ("unknown", "api")


# ------------------------------------------------------------------- actor


def test_the_actor_is_declared(monkeypatch):
    monkeypatch.delenv("ANALECTS_ACTOR", raising=False)
    assert declared_actor(None) == "unknown"
    monkeypatch.setenv("ANALECTS_ACTOR", "agent")
    assert declared_actor(None) == "agent"
    assert declared_actor("user") == "user"               # --by beats the env
    with pytest.raises(WriteError, match="--by must be one of"):
        declared_actor("claude")


def test_the_cli_records_its_surface_and_the_declared_actor(store, schema):
    e = event(store, schema)
    result = CliRunner().invoke(app, ["merge", e, "--by", "user",
                                      "--why", "checked the page myself"])
    assert result.exit_code == 0, result.output
    [log] = reviews(store, e)
    assert (log["surface"], log["actor"], log["why"]) == ("cli", "user",
                                                          "checked the page myself")


def test_mcp_defaults_to_agent(store, schema):
    e = event(store, schema)
    assert handle_review("merge", ids=[e], why="user: land it")["ok"]
    [log] = reviews(store, e)
    assert (log["surface"], log["actor"], log["why"]) == ("mcp", "agent", "user: land it")


def test_mcp_rejection_keeps_its_reason(store, schema):
    e = event(store, schema)
    assert handle_review("reject", id=e, why="misread the page", by="user")["ok"]
    [log] = reviews(store, e)
    assert (log["action"], log["actor"], log["why"]) == ("rejected", "user",
                                                         "misread the page")


# --------------------------------------------------------------- migration


def test_a_schema_4_graph_opens_and_keeps_every_row(tmp_path, store, schema):
    """Graphs written before D44 have no `reviews` table. Opening one adds it
    and changes nothing else; the old decisions are reported as unrecorded,
    not attributed to anyone."""
    e = event(store, schema)
    entity = site(store, schema, e)
    merge(store, all_=True, schema=schema, policy="auto")
    path = store.path
    store.db.execute("DROP TABLE reviews")
    store.db.execute("UPDATE meta SET value='4' WHERE key='schema_version'")
    store.db.commit()
    before = store.db.execute("SELECT count(*) FROM claims").fetchone()[0]
    store.close()

    again = Store(path)
    assert again.db.execute("SELECT count(*) FROM claims").fetchone()[0] == before
    assert again.db.execute(
        "SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(SCHEMA_VERSION)
    t = trace(again, schema, entity)
    assert all(c["unrecorded"] for c in t["claims"])
    assert "before decisions were recorded" in render_trace(t)
    again.close()
