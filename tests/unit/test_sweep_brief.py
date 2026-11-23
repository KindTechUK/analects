"""Slice 19: the brief is the prompt, and a result can carry documents (D46b, D46c).

Slice 18's machinery was generic, but running two sweeps meant hand-writing six
researcher prompts, and what those prompts knew — a register's endpoint, the
shell-company naming convention sites are filed under, which trackers block, that
a grid operator publishes only aggregates — stayed in them. The same sweep handed
back 44 updates on existing members, and there was nowhere for them to go.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.scopes import (candidate_add, candidate_resolve, channel_add,
                            channels_from_pack, render_sweep_brief, sweep_brief,
                            sweep_record)
from analects.core.writes import merge
from analects.mcp.server import handle_read
from tests.unit.test_scopes import event, kilbrae, world          # noqa: F401

PAGE = ("FAIRVIEW, Mo. — The board approved the data centre's abatement on Tuesday. "
        "Alder Campus will reach 240 MW, the developer told the board.")


def with_channels(store, schema, org):
    kilbrae(store, schema, org)
    channels_from_pack(store, schema, "kilbrae-sites")
    return "kilbrae-sites"


# ------------------------------------------------------------------ the brief


def test_the_brief_carries_what_a_prompt_used_to(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    b = sweep_brief(store, schema, scope, "tdlr")
    text = render_sweep_brief(b)
    assert "campuses Kilbrae develops or operates" in text          # who belongs
    assert "DC<n>, LLC" in text                                     # the playbook
    assert "LocationCity and LocationCounty take codes" in text     # a trap
    assert "official_record" in text                                # what is evidence
    assert "Alder Campus" in text and "Loma County" in text         # members, placed
    assert "do not" in text.lower() and "run any analects command" in text
    assert '"documents"' in text and '"same_as"' in text            # the results shape


def test_the_return_shape_lists_source_types_and_keeps_relations_apart(store, schema,
                                                                       world):
    """The shape once read `"property": "<a property — OR use \"edge\"…>"` and
    `"source_type": "<press_release | … >"`: researchers wrote `"property": "edge"`
    and invented source types, and analects refused both."""
    org, _, _ = world
    scope = with_channels(store, schema, org)
    shape = sweep_brief(store, schema, scope, "tdlr")["results_shape"]
    doc = shape["documents"][0]
    mention = doc["mentions"][0]
    assert "edge" in mention and "note" in mention and "OR" not in mention["property"]
    # a bound or a range stays in the value, which analects parses ("up to 225" is a
    # high only); a note is never stored with the claim, so it carries no figure
    assert "up to" in mention["value"] and "range" not in mention["note"]
    for kind in ("official_record", "management_statement", "primary_filing", "reporting"):
        assert kind in doc["source_type"]
    assert "…" not in doc["source_type"]


def test_a_channels_brief_keeps_only_decisions_that_bear_on_it(store, schema, world):
    """A list's brief once carried every decision in the scope: hundreds of
    discharged conditions from a register, thousands of words per researcher."""
    org, _, _ = world
    scope = with_channels(store, schema, org)
    for name, channel in (("Grove Pad", "tdlr"), ("Pine Ridge Permit 7", "newsroom"),
                          ("Hazel Yard", "newsroom")):
        c = candidate_add(store, schema, scope, name, channel=channel)
        candidate_resolve(store, schema, c["id"], "unsourced", why="nothing names it")
    candidate_add(store, schema, scope, "Hazel Yard North", channel="tdlr")   # open
    text = render_sweep_brief(sweep_brief(store, schema, scope, "tdlr"))
    assert "Grove Pad: unsourced" in text            # decided on this channel
    assert "Hazel Yard: unsourced" in text           # elsewhere, but like an open name
    assert "Pine Ridge Permit 7" not in text
    assert "and 1 other decided on other channels" in text


def test_every_decision_like_an_open_name_is_kept(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    for name in ("Hazel Yard North", "Hazel Yard South"):
        c = candidate_add(store, schema, scope, name, channel="newsroom")
        candidate_resolve(store, schema, c["id"], "unsourced", why="nothing names it")
    candidate_add(store, schema, scope, "Hazel Yard", channel="tdlr")          # open
    text = render_sweep_brief(sweep_brief(store, schema, scope, "tdlr"))
    assert "Hazel Yard North: unsourced" in text and "Hazel Yard South: unsourced" in text


def test_the_brief_says_what_is_already_decided_and_still_open(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    gone = candidate_add(store, schema, scope, "Grove Pad")
    candidate_resolve(store, schema, gone["id"], "unsourced", why="nothing names it")
    candidate_add(store, schema, scope, "Hazel Yard")
    text = render_sweep_brief(sweep_brief(store, schema, scope, "newsroom"))
    assert "Grove Pad: unsourced" in text
    assert "Hazel Yard" in text and "still unplaced" in text


def test_a_brief_is_per_channel(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    tdlr = render_sweep_brief(sweep_brief(store, schema, scope, "tdlr"))
    press = render_sweep_brief(sweep_brief(store, schema, scope, "local-press"))
    assert "SearchProjects" in tdlr and "SearchProjects" not in press
    assert "county by county" in press and "not by the company" in press
    with pytest.raises(ValueError, match="no channel"):
        sweep_brief(store, schema, scope, "gossip")


def test_due_writes_one_brief_per_due_channel(store, schema, world, tmp_path):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    sweep_record(store, schema, scope, {"checked": [{"channel": "newsroom"}]})
    out = CliRunner().invoke(app, ["sweep", "brief", scope, "--due", "--out", str(tmp_path)])
    assert out.exit_code == 0, out.output
    written = {p.name for p in tmp_path.iterdir()}
    assert f"{scope}.newsroom.md" not in written, "a channel just checked is not due"
    assert f"{scope}.tdlr.md" in written


# -------------------------------------------------------------- the documents


def mention(**kw):
    return {"entity_text": "Alder Campus", "type": "data_center", "locator": "para. 2", **kw}


def test_a_document_is_checked_and_staged(store, schema, world):
    """The path the 44 dropped updates had no way to take: a researcher returns the
    text it read and what it says, and the ordinary write path does the rest."""
    org, _, _ = world
    scope = with_channels(store, schema, org)
    out = sweep_record(store, schema, scope, {
        "checked": [{"channel": "local-press"}],
        "documents": [{"url": "https://press.example/abatement", "source_type": "reporting",
                       "published_at": "2026-04-14", "text": PAGE,
                       "mentions": [mention(property="it_power_mw", value="240",
                                            quote="Alder Campus will reach 240 MW")]}]})
    [doc] = out["documents"]
    assert doc.get("error") is None and doc["staged"]["claim"] == 1
    merge(store, all_=True, schema=schema, policy="auto")
    assert "240 MW" in CliRunner().invoke(app, ["get", "Alder Campus"]).output


def test_a_quote_that_is_not_in_the_document_is_refused_by_name(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    out = sweep_record(store, schema, scope, {
        "checked": [{"channel": "local-press"}],
        "documents": [{"url": "https://press.example/x", "source_type": "reporting",
                       "text": PAGE,
                       "mentions": [mention(property="it_power_mw", value="900",
                                            quote="Alder Campus will reach 900 MW")]}]})
    [doc] = out["documents"]
    assert doc["refused"] == [{"mention": "Alder Campus",
                               "why": doc["refused"][0]["why"]}]
    assert "quote" in doc["refused"][0]["why"]
    assert not doc.get("staged")


def test_one_bad_document_does_not_take_the_others_down(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    out = sweep_record(store, schema, scope, {
        "checked": [{"channel": "local-press"}],
        "documents": [
            {"url": "https://press.example/missing", "source_type": "reporting",
             "text_file": "/nowhere/at/all.txt",
             "mentions": [mention(property="it_power_mw", value="240",
                                  quote="Alder Campus will reach 240 MW")]},
            {"url": "https://press.example/good", "source_type": "reporting", "text": PAGE,
             "mentions": [mention(property="status", value="permitted",
                                  quote="The board approved the data centre's abatement on Tuesday.")]}]})
    bad, good = out["documents"]
    assert bad["error"] and good["staged"]


def test_the_researcher_can_fold_a_renamed_candidate_into_the_first(store, schema, world):
    """"Starcloud satellite" and "Starcloud-1" were two candidates for one thing,
    because rediscovery is keyed on the name."""
    org, _, _ = world
    scope = with_channels(store, schema, org)
    first = candidate_add(store, schema, scope, "Grove Pad")
    again = candidate_add(store, schema, scope, "the Grove deployment", same_as="Grove Pad")
    assert again["id"] == first["id"] and again["seen_before"]


def test_a_renamed_candidate_is_pointed_out(store, schema, world):
    """D53: rediscovery through the resolver as well as the name. Said, not
    decided — the researcher folds it in with same_as, or leaves it."""
    org, _, _ = world
    scope = with_channels(store, schema, org)
    first = candidate_add(store, schema, scope, "Grove satellite")
    renamed = candidate_add(store, schema, scope, "Grove-1")
    assert renamed["id"] != first["id"]
    assert renamed["looks_like"]["id"] == first["id"]
    # numbered differently is a different thing, however alike
    candidate_add(store, schema, scope, "Grove-2 station")
    other = candidate_add(store, schema, scope, "Grove-3 station")
    assert not other.get("looks_like")


# ------------------------------------------------------------- the surfaces


def test_cli_and_mcp_give_the_same_brief(store, schema, world):
    org, _, _ = world
    scope = with_channels(store, schema, org)
    core = sweep_brief(store, schema, scope, "trackers")
    cli = CliRunner().invoke(app, ["sweep", "brief", scope, "--channel", "trackers", "--json"])
    assert cli.exit_code == 0, cli.output
    assert json.loads(cli.output) == json.loads(json.dumps(core))
    mcp = handle_read("sweep_brief", set=scope, channel="trackers")
    assert mcp["ok"] and mcp["text"] == render_sweep_brief(core)


def test_mcp_can_record_a_document(store, schema, world):
    from analects.mcp.server import handle_write
    org, _, _ = world
    scope = with_channels(store, schema, org)
    out = handle_write("sweep_record", scope=scope, results={
        "checked": [{"channel": "local-press"}],
        "documents": [{"url": "https://press.example/mcp", "source_type": "reporting",
                       "text": PAGE,
                       "mentions": [mention(property="it_power_mw", value="240",
                                            quote="Alder Campus will reach 240 MW")]}]})
    assert out["ok"] and out["documents"][0]["staged"]
