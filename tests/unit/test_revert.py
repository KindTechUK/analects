"""Slice 26: undoing merged work — a revert waits for a person, then rejects what
the changeset merged, and travels like any decision (D49e). Invented names (D29b)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.bundles import dataset_init, export, rebuild
from analects.core.read import get_entity
from analects.core.revert import stage_revert
from analects.core.sources import add_event
from analects.core.trace import render_trace, trace
from analects.core.writes import WriteError, add_claim, add_entity, merge

TEXT = "The Alder campus is planned at 1.2 GW. The Alder campus will draw 1,500 MW."


@pytest.fixture
def alder(store, schema):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/a",
                        source_type="press_release", locator="p.1",
                        quote="The Alder campus is planned at 1.2 GW.", text=TEXT,
                        published_at="2026-09-01")
    s = add_entity(store, schema, type_name="data_center",
                   fields={"name": "Alder Campus", "country": "US", "region": "TX",
                           "it_power_mw": "1200"},
                   from_event=e.id, rejected_candidates="none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return s


@pytest.fixture
def bad_work(store, schema, alder):
    """An agent's changeset, accepted by a person, that turned out to be wrong."""
    cs = store.new_changeset("refresh: power")
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/b",
                        source_type="press_release", locator="p.2",
                        quote="The Alder campus will draw 1,500 MW.", text=TEXT,
                        published_at="2026-09-20", changeset_id=cs)
    c = add_claim(store, schema, entity_id=alder, prop="it_power_mw", raw="1500",
                  from_event=e.id, changeset_id=cs).id
    merge(store, [c], schema=schema, actor="user")         # a person accepted it
    assert store.get("claims", c).status == "merged"
    return cs, c, e.id


def power(store, schema, alder):
    return get_entity(store, schema, alder).state["it_power_mw"].current.stored["value"]


def test_a_revert_waits_then_rejects_what_was_merged(store, schema, alder, bad_work):
    cs, claim, event = bad_work
    assert power(store, schema, alder) == 1500
    r = stage_revert(store, cs, "the 1,500 MW was grid capacity")
    assert r["rows"] == {"events": 1, "claims": 1}
    merge(store, all_=True, schema=schema)                  # a bulk merge holds it
    assert store.get("decisions", r["decision"]).status == "staged"
    counts = merge(store, [r["decision"]], schema=schema, actor="user")
    assert counts["reverted claims"] == 1 and counts["reverted events"] == 1
    assert store.get("claims", claim).status == "rejected"
    assert power(store, schema, alder) == 1200
    reviews = store.query("SELECT * FROM reviews WHERE target_id=? ORDER BY created_at", (claim,))
    assert reviews[-1].via == "revert" and reviews[-1].root_id == r["decision"]
    text = render_trace(trace(store, schema, alder, "it_power_mw"))
    assert "reverted" in text and "grid capacity" in text


def test_a_revert_needs_a_reason_and_merged_work(store, schema, alder, bad_work):
    cs, _, _ = bad_work
    with pytest.raises(WriteError, match="say why"):
        stage_revert(store, cs, "")
    empty = store.new_changeset("nothing")
    with pytest.raises(WriteError, match="nothing merged"):
        stage_revert(store, empty, "why not")
    with pytest.raises(WriteError, match="not a changeset"):
        stage_revert(store, "cs_nope", "why not")


def test_work_resting_on_it_refuses_the_revert(store, schema, alder, bad_work):
    cs, _, event = bad_work
    other = store.new_changeset("someone else's")
    add_claim(store, schema, entity_id=alder, prop="region", raw="TX", from_event=event,
              changeset_id=other)
    merge(store, changeset_id=other, schema=schema, policy="auto")
    with pytest.raises(WriteError, match="rests on"):
        stage_revert(store, cs, "wrong")


def test_only_one_revert_waits_at_a_time(store, schema, alder, bad_work):
    cs, _, _ = bad_work
    stage_revert(store, cs, "wrong")
    with pytest.raises(WriteError, match="already waiting"):
        stage_revert(store, cs, "wrong again")


def test_a_revert_replays_through_a_rebuild(store, schema, alder, bad_work, tmp_path):
    cs, claim, _ = bad_work
    r = stage_revert(store, cs, "grid capacity, not IT power")
    merge(store, [r["decision"]], schema=schema, actor="user")
    ds = tmp_path / "ds"
    dataset_init(ds, schema)
    export(store, schema, ds)
    fresh = tmp_path / "fresh.db"
    rebuild(ds, fresh, schema)
    from analects.core.store import open_store
    other = open_store(fresh)
    assert other.get("claims", claim).status == "rejected"
    assert power(other, schema, alder) == 1200


def test_cli(store, schema, alder, bad_work):
    cs, _, _ = bad_work
    out = CliRunner().invoke(app, ["revert", cs, "--why", "grid capacity"])
    assert out.exit_code == 0, out.output
    assert "waits for a person" in out.output and "1 claims" in out.output
    out = CliRunner().invoke(app, ["review"])
    assert "REVERT" in out.output
