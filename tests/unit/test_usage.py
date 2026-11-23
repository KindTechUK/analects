"""Slice 35: a run says what it used, whatever ran it (D60).

The Scottish scope took five research runs and a session recording them, and
nothing kept what they used. analects never calls a model, so it cannot measure a
run: whoever ran it discloses it — exact counts from an API or a CLI's log, a
person's reading of a console, or, from a chat app that shows none, just the
model and "not known". Invented runs throughout.
"""

from __future__ import annotations

import pytest
import yaml

from analects.core.bundles import _manifests, export, pull, rebuild
from analects.core.config import load_config
from analects.core.scopes import sweep_record
from analects.core.store import open_store
from analects.core.usage import check_usage, provider_of, usage_add, usage_rows
from analects.core.verify import verify
from analects.core.writes import WriteError
from analects.mcp.server import handle_read, handle_write

from .test_coord import SCOPE, ada_sweeps, shared                 # noqa: F401
from .test_contrib import scene                                    # noqa: F401
from .test_scopes import kilbrae, world                           # noqa: F401

CLI_RUN = {"provider": "anthropic", "model": "claude-example-4", "known": "measured",
           "basis": "a CLI's session log", "requests": 40,
           "tokens": {"input": 400, "cached_input": 3_000_000, "cache_write": 150_000,
                      "output": 20_000},
           "tools": {"web_searches": 25, "page_fetches": 30}, "active_seconds": 900}
APP_RUN = {"model": "gemini-example-pro", "known": "unknown",
           "basis": "the app shows none", "tools": {"web_searches": 12}}


def test_a_disclosure_is_counts_and_how_they_are_known():
    rows = check_usage([CLI_RUN, APP_RUN])
    assert rows[0]["cached_input_tokens"] == 3_000_000 and rows[0]["known"] == "measured"
    # a chat app's run: the model, what it can count, and "not known" — nothing guessed
    assert rows[1]["provider"] == "google" and rows[1]["known"] == "unknown"
    assert rows[1]["output_tokens"] is None and rows[1]["web_searches"] == 12
    assert provider_of("gpt-example") == "openai" and provider_of("house-model") is None


@pytest.mark.parametrize("entry, says", [
    ({**CLI_RUN, "prompt": "find every site"}, "counts only"),
    ({**CLI_RUN, "model": ""}, "names its model"),
    ({**CLI_RUN, "known": "unknown"}, "say how they are known"),
    ({**CLI_RUN, "tokens": {"output": 10, "reasoning": 20}}, "part of output"),
    ({**CLI_RUN, "tokens": {"input": -1}}, "a count"),
    ({**CLI_RUN, "tokens": {"thinking": 5}}, "unknown tokens kind"),
    ({**CLI_RUN, "known": "guessed"}, "known is one of"),
])
def test_anything_but_counts_is_refused(entry, says):
    with pytest.raises(WriteError, match=says):
        check_usage(entry)


def test_a_sweep_records_what_its_run_used(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = sweep_record(store, schema, "kilbrae-sites", {
        "new_channels": [{"name": "newsroom", "kind": "newsroom"}],
        "checked": [{"channel": "newsroom"}], "run": {"usage": [CLI_RUN, APP_RUN]}},
        cfg=load_config())
    assert out["usage"] == 2
    rows = usage_rows(store, "kilbrae-sites")
    assert {r["sweep_id"] for r in rows} == {out["sweep_id"]}
    assert rows[0]["label"] == "sweep: newsroom"
    silent = sweep_record(store, schema, "kilbrae-sites",
                          {"checked": [{"channel": "newsroom"}]}, cfg=load_config())
    assert silent["usage"] is None
    with pytest.raises(WriteError, match="run is"):
        sweep_record(store, schema, "kilbrae-sites",
                     {"checked": [{"channel": "newsroom"}], "run": {"transcript": "x"}})


def test_usage_is_disclosed_afterwards_for_a_sweep_or_a_piece_of_work(store, schema,
                                                                      world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    sw = sweep_record(store, schema, "kilbrae-sites", {
        "new_channels": [{"name": "newsroom", "kind": "newsroom"}],
        "checked": [{"channel": "newsroom"}]}, cfg=load_config())
    out = usage_add(store, schema, "kilbrae-sites", CLI_RUN, sweep=sw["sweep_id"])
    assert out["about"] == sw["changeset"]
    later = usage_add(store, schema, "kilbrae-sites", [APP_RUN],
                      label="the session that recorded it")
    assert later["sweep"] is None and len(usage_rows(store, "kilbrae-sites")) == 2
    with pytest.raises(WriteError, match="no sweep"):
        usage_add(store, schema, "kilbrae-sites", CLI_RUN, sweep="sw_nothing")


def test_every_surface_takes_a_disclosure(store, schema, world, tmp_path):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = handle_write("usage_add", scope="kilbrae-sites", usage=[APP_RUN],
                       label="asked over MCP")
    assert out["ok"], out
    assert "gemini-example-pro (unknown)" in out["text"]
    fp = handle_read("footprint", set="kilbrae-sites")
    assert fp["ok"] and fp["coverage"] == {"runs": 1, "disclosed": 0, "unknown": [
        {"label": "asked over MCP", "by": fp["coverage"]["unknown"][0]["by"],
         "models": ["gemini-example-pro"], "tools": 12}]}


# ------------------------------------------------------------ in a dataset


def test_usage_travels_with_its_sweep_and_stays_with_a_local_one(shared, schema,
                                                                 tmp_path):
    out = ada_sweeps(shared, schema, run={"usage": [CLI_RUN]})
    [(d, m)] = [(d, m) for d, m in _manifests(shared["ds"])
                if (m.get("changeset") or {}).get("agent") == "press"]
    assert m["counts"].get("usage") == 1
    rebuilt = rebuild(shared["ds"], tmp_path / "again.db", schema)
    assert rebuilt["rows"]["usage"] == 1
    [row] = usage_rows(open_store(tmp_path / "again.db"), SCOPE)
    assert row["sweep_id"] == out["sweep_id"] and row["cached_input_tokens"] == 3_000_000
    with shared["tester"] as t:
        local = sweep_record(t, schema, SCOPE, {"checked": [{"channel": "private-list"}],
                                                "run": {"usage": [APP_RUN]}})
        written = export(t, schema, shared["ds"])
    assert any(s["changeset"] == local["changeset"] for s in written["skipped"])


@pytest.mark.parametrize("rule, fails", [("asked", False), ("required", True)])
def test_a_dataset_can_ask_every_run_to_say(shared, schema, rule, fails):
    doc = yaml.safe_load((shared["ds"] / "dataset.yaml").read_text())
    (shared["ds"] / "dataset.yaml").write_text(yaml.safe_dump({**doc,
                                                               "disclose_usage": rule}))
    ada_sweeps(shared, schema)
    r = verify(shared["ds"], schema)
    said = [x for b in r["bundles"] for x in b["errors"] + b["warnings"]
            if "does not say what the run used" in x]
    assert said and r["ok"] is not fails
    # "not known" is an answer
    ada_sweeps(shared, schema, run={"usage": [APP_RUN]})
    last = verify(shared["ds"], schema)["bundles"][-1]
    assert not [x for x in last["errors"] + last["warnings"] if "what the run used" in x]


def test_a_new_dataset_asks(scene, schema):                        # noqa: F811
    doc = yaml.safe_load((scene["ds"] / "dataset.yaml").read_text())
    assert doc["disclose_usage"] == "asked"


def test_a_sweep_disclosed_afterwards_passes_verify(shared, schema):
    """Review, slice 35: `analects usage add --sweep` records in a new bundle, and
    verify looked only in the sweep's own, so the fix it suggested never
    satisfied it."""
    doc = yaml.safe_load((shared["ds"] / "dataset.yaml").read_text())
    (shared["ds"] / "dataset.yaml").write_text(yaml.safe_dump({**doc,
                                                               "disclose_usage": "required"}))
    out = ada_sweeps(shared, schema)
    assert not verify(shared["ds"], schema)["ok"]
    with shared["ada"] as a:
        usage_add(a, schema, SCOPE, APP_RUN, sweep=out["sweep_id"])
        export(a, schema, shared["ds"])
    assert verify(shared["ds"], schema)["ok"]


def test_the_example_shape_left_in_says_what_to_do():
    from analects.core.usage import SHAPE
    with pytest.raises(WriteError, match="still the example shape"):
        check_usage([SHAPE])
    with pytest.raises(WriteError, match="still the placeholder"):
        check_usage({**CLI_RUN, "tokens": {"input": "<fresh input>"}})
