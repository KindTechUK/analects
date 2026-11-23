"""Slice 5: ops batches — references, atomicity, and the one dispatcher (D31)."""

from __future__ import annotations

import json

import pytest

from analects.core.claims import entity_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.ops import OpsError, apply_op, load_ops, run_ops
from analects.core.writes import merge

DOC = ("Crusoe said the Abilene campus will reach 200 MW in 2026 and that it "
       "raised $3.4bn to build it.")


def batch(**over):
    ops = [
        {"op": "event", "as": "$e", "source": "https://crusoe.test/abilene",
         "type": "press_release", "locator": "¶2",
         "quote": "the Abilene campus will reach 200 MW in 2026", "text": DOC,
         "published_at": "2026-02-01"},
        {"op": "entity", "as": "$site", "type": "data_center", "from": "$e",
         "fields": {"name": "Abilene", "country": "US", "region": "TX",
                    "status": "construction"},
         "rejected_candidates": "none"},
        {"op": "claim", "entity": "$site", "property": "it_power_mw",
         "value": "200", "from": "$e", "valid_from": "2026-01-01"},
    ]
    ops[-1].update(over)
    return ops


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def test_a_batch_binds_names_for_later_ops(store, schema):
    result = run_ops(store, schema, batch())
    assert [r.op for r in result.results] == ["event", "entity", "claim"]
    assert set(result.refs) == {"$e", "$site"}
    merge(store, all_=True)
    state = entity_state(store, schema.entity("data_center"),
                         result.refs["$site"], Config(dict(DEFAULT_CONFIG)))
    assert state["it_power_mw"].current.stored["value"] == 200


def test_money_is_not_a_reference(store, schema):
    """D4b, the reason references are identifiers: `$3.4bn` is a capex figure."""
    ops = batch()
    ops[0]["quote"] = "it raised $3.4bn to build it"
    ops.append({"op": "claim", "entity": "$site", "property": "capex",
                "value": "$3.4bn", "from": "$e"})
    result = run_ops(store, schema, ops)
    merge(store, all_=True)
    state = entity_state(store, schema.entity("data_center"),
                         result.refs["$site"], Config(dict(DEFAULT_CONFIG)))
    assert state["capex"].current.stored["value"] == 3.4e9


def test_a_dollar_in_a_quote_is_left_alone(store, schema):
    """A reference is only read where a reference belongs (D31b)."""
    ops = batch()
    ops[0]["quote"] = "it raised $3.4bn to build it"
    run_ops(store, schema, ops)
    assert "$3.4bn" in store.query("SELECT * FROM events")[0].quote


def test_an_unknown_reference_names_what_is_bound(store, schema):
    ops = batch()
    ops[2]["entity"] = "$nowhere"
    with pytest.raises(OpsError, match=r"\$nowhere is not defined"):
        run_ops(store, schema, ops)


def test_a_failed_batch_leaves_nothing_behind(store, schema):
    """Atomicity (D31): rows are append-only, so half a batch cannot be tidied."""
    ops = batch(property="not_a_property")
    with pytest.raises(OpsError, match="no property"):
        run_ops(store, schema, ops)
    for table in ("events", "entities", "claims"):
        assert store.query(f"SELECT * FROM {table}") == [], table


def test_the_failing_op_is_named(store, schema):
    with pytest.raises(OpsError, match=r"op 3 \(claim\)"):
        run_ops(store, schema, batch(property="not_a_property"))


def test_a_quote_that_is_not_in_the_source_still_stops_the_batch(store, schema):
    """Hard rule 6 applies to batched writes exactly as it does to single ones."""
    ops = batch()
    ops[0]["quote"] = "the campus will reach 900 MW"
    with pytest.raises(OpsError, match="quote not found"):
        run_ops(store, schema, ops)
    assert store.query("SELECT * FROM events") == []


def test_the_same_claim_twice_from_one_event_is_stored_once(store, schema):
    """D31d: what makes re-running an import a no-op rather than a second copy.

    The second batch reuses the event (same source, locator and quote) and then
    says the same thing about the same site, which is nothing new.
    """
    run_ops(store, schema, batch())
    before = len(store.query("SELECT * FROM claims"))
    again = run_ops(store, schema, [batch()[0], batch()[2] | {"entity": "Abilene"}])
    assert len(store.query("SELECT * FROM claims")) == before
    assert [r.reused for r in again.results] == [True, True]


def test_a_relation_is_deduplicated_too(store, schema):
    """Relations are claims, but they are inserted on their own path (D31d)."""
    ops = batch()
    ops.insert(1, {"op": "entity", "as": "$org", "type": "organisation",
                   "from": "$e", "fields": {"name": "Crusoe", "type": "company"},
                   "rejected_candidates": "none"})
    ops[2]["edges"] = {"operator": "$org"}
    run_ops(store, schema, ops)
    before = len(store.query("SELECT * FROM claims WHERE property='operator'"))
    again = run_ops(store, schema, [ops[0], {"op": "relation", "subject": "Abilene",
                                             "edge": "operator", "object": "Crusoe",
                                             "from": "$e"}])
    assert len(store.query("SELECT * FROM claims WHERE property='operator'")) == before
    assert again.results[-1].reused

    # a different value from the same event is NOT the same claim
    run_ops(store, schema, [ops[0], {"op": "claim", "entity": "Abilene",
                                     "property": "it_power_mw", "value": "250",
                                     "from": "$e", "valid_from": "2026-01-01"}])
    assert len(store.query(
        "SELECT * FROM claims WHERE property='it_power_mw'")) == 2


def test_an_empty_batch_says_so(store, schema):
    with pytest.raises(OpsError, match="empty ops batch"):
        run_ops(store, schema, [])


def test_an_unknown_op_lists_the_known_ones(store, schema):
    with pytest.raises(OpsError, match="Known:"):
        run_ops(store, schema, [{"op": "invent"}])


def test_as_must_be_a_name(store, schema):
    ops = batch()
    ops[0]["as"] = "e"
    with pytest.raises(OpsError, match='"as" must be a name'):
        run_ops(store, schema, ops)


def test_load_ops_takes_either_shape(tmp_path):
    bare = tmp_path / "a.json"
    bare.write_text(json.dumps([{"op": "event"}]))
    wrapped = tmp_path / "b.json"
    wrapped.write_text(json.dumps({"ops": [{"op": "event"}]}))
    assert load_ops(bare) == load_ops(wrapped) == [{"op": "event"}]
    bad = tmp_path / "c.json"
    bad.write_text(json.dumps({"nope": 1}))
    with pytest.raises(OpsError, match="expected a list of ops"):
        load_ops(bad)


def test_apply_op_is_the_shape_the_mcp_tool_takes(store, schema):
    """One dispatcher for CLI, MCP and imports (D17), so they cannot drift."""
    result = apply_op(store, schema, {
        "op": "event", "source": "https://crusoe.test/abilene",
        "type": "press_release", "locator": "¶2",
        "quote": "the Abilene campus will reach 200 MW in 2026", "text": DOC})
    assert result.id.startswith("ev_")
    # `from_event` is the MCP parameter name; `from` is the CLI's. Both work.
    entity = apply_op(store, schema, {
        "op": "entity", "type": "data_center", "from_event": result.id,
        "fields": {"name": "Abilene", "country": "US"},
        "rejected_candidates": "none"})
    assert entity.id.startswith("en_")
