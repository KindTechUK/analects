"""Slice 30: one prompt out, one report in, and the process remembers (D55).

A research run is done by whatever researches best, without analects. The graph writes
the prompt that starts it and records what comes back. These tests hold the loop
to its promise: the second run starts where the first stopped — it is told what
was found, what was tried and came up empty, the leads left over and what was
learnt about each channel — and nothing kept local is ever in a prompt.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core import fetch as fetching
from analects.core.brief import brief_json, build_brief, render_brief
from analects.core.bundles import keep_local
from analects.core.config import load_config
from analects.core.notes import defer
from analects.core.privacy import PrivateError
from analects.core.refresh import refresh_brief
from analects.core.research import render_research_prompt, research_prompt
from analects.core.scopes import (candidate_add, candidate_resolve, channel_add, channels,
                            channels_from_pack, render_sweep_brief, scope_doc,
                            sweep_brief, sweep_record)
from analects.core.writes import WriteError, merge
from analects.mcp.server import handle_read, handle_write
from tests.unit.test_scopes import event, kilbrae, world          # noqa: F401

PAGE = ("FAIRVIEW, Mo. — The board approved the data centre's abatement on Tuesday. "
        "Alder Campus will reach 240 MW, the developer told the board.")


def scope_with_channels(store, schema, org):
    kilbrae(store, schema, org)
    channels_from_pack(store, schema, "kilbrae-sites")
    return "kilbrae-sites"


def with_a_gap(store, schema, sites):
    """One local report says Alder moved on: an unverified update, and so a task."""
    from analects.core.sources import add_event
    from analects.core.writes import add_claim
    ev, _, _ = add_event(store, schema.source_types, url="https://ledger.example/alder",
                         source_type="reporting", locator="para. 1",
                         quote="work on the Alder campus has begun",
                         text="Loma — work on the Alder campus has begun, the county said.",
                         published_at="2026-08-01")
    add_claim(store, schema, entity_id=sites["Alder"], prop="status", raw="construction",
              from_event=ev.id, valid_from="2026-07-20")
    merge(store, all_=True, schema=schema, policy="auto")


def prompt(store, schema, scope, **kw):
    return render_research_prompt(research_prompt(store, schema, scope, **kw))


def config(tmp_path, **kw):
    import yaml
    (tmp_path / "analects.yaml").write_text(yaml.safe_dump(kw))
    return load_config()


# ------------------------------------------------------------------ the prompt


def test_one_prompt_says_what_a_research_run_needs(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    text = prompt(store, schema, scope)
    for section in ("THE TOPIC", "WHAT WE HOLD (4)", "WHAT TO FIND", "WHERE TO LOOK",
                    "HOW TO ANSWER", "WHERE I LOOKED"):
        assert section in text, section
    assert "campuses Kilbrae develops or operates" in text
    assert "Alder Campus (Loma County, TX, US): announced" in text
    assert "DC<n>, LLC" in text                         # a channel's playbook
    assert "never looked at" in text
    # the researcher needs no analects and returns no JSON
    assert "analects " not in text.split("HOW TO ANSWER")[1]
    assert '"documents"' not in text


def test_the_prompt_says_what_is_settled_and_what_is_open(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    gone = candidate_add(store, schema, scope, "Grove Pad")
    candidate_resolve(store, schema, gone["id"], "unsourced", why="nothing names it")
    candidate_add(store, schema, scope, "Hazel Yard", url="https://t.example/hazel")
    text = prompt(store, schema, scope)
    assert "Grove Pad: unsourced" in text.split("SETTLED")[1]
    assert "Hazel Yard — https://t.example/hazel" in text


def test_the_prompt_ranks_the_gaps_and_caps_them(store, schema, world):
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    with_a_gap(store, schema, sites)
    p = research_prompt(store, schema, scope)
    assert p["tasks"][0]["name"] == "Alder Campus"
    text = render_research_prompt(p)
    assert "1. Alder Campus — status: we hold announced" in text
    assert "find a second, independent one" in text
    assert len(research_prompt(store, schema, scope, limit=1)["tasks"]) == 1


def test_an_importer_channel_is_not_the_researchers_to_search(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    channel_add(store, scope, "epoch", kind="importer", how="analects import epoch-data-centers x")
    text = prompt(store, schema, scope)
    assert "epoch [importer]" in text and "nothing to search" in text
    assert "analects import" not in text


# --------------------------------------------------------- nothing local leaves


def test_nothing_kept_local_is_in_a_prompt(store, schema, world):
    org, sites, e = world
    scope = scope_with_channels(store, schema, org)
    channel_add(store, scope, "private-list", kind="list", local_only=True)
    secret = candidate_add(store, schema, scope, "Quill Pad", channel="private-list")
    candidate_resolve(store, schema, secret["id"], "unsourced", why="only the list names it")
    candidate_add(store, schema, scope, "Rook Yard", channel="private-list")
    keep_local(store, [sites["Birch"]], "named only on the private list")
    for text in (prompt(store, schema, scope),
                 render_sweep_brief(sweep_brief(store, schema, scope, "newsroom"))):
        assert "private-list" not in text
        assert "Quill Pad" not in text and "Rook Yard" not in text
        assert "Birch Campus" not in text
        assert "Alder Campus" in text
    tasks = refresh_brief(store, schema, scope=scope)["briefs"][0]["tasks"]
    assert sites["Birch"] not in {t["entity"] for t in tasks}


def test_a_local_channels_own_brief_keeps_its_rows_and_says_so(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    channel_add(store, scope, "private-list", kind="list", local_only=True)
    candidate_add(store, schema, scope, "Rook Yard", channel="private-list")
    text = render_sweep_brief(sweep_brief(store, schema, scope, "private-list"))
    assert text.startswith("LOCAL ONLY")
    assert "Rook Yard" in text


def test_a_private_term_refuses_the_prompt_and_names_where(store, schema, world, tmp_path):
    org, sites, e = world
    scope = scope_with_channels(store, schema, org)
    config(tmp_path, private_terms=["Zephyr"])
    candidate_add(store, schema, scope, "Zephyr Ridge", url="https://t.example/z")
    with pytest.raises(PrivateError, match="'Zephyr' on line"):
        research_prompt(store, schema, scope)
    with pytest.raises(PrivateError):
        sweep_brief(store, schema, scope, "newsroom")
    out = CliRunner().invoke(app, ["sweep", "brief", scope])
    assert out.exit_code != 0 and "Zephyr Ridge" not in out.output


def test_claiming_a_local_channel_never_asks_the_peer(store, schema, world, monkeypatch):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    channel_add(store, scope, "private-list", kind="list", local_only=True)
    asked = []

    class Peer:
        def call(self, tool, args):
            asked.append(args)
            return {"lease": {"id": "ls_x", "by": "tester", "until": "2026-09-24T12:00"}}

    import analects.cli.main as cli
    monkeypatch.setattr(cli, "_peer", lambda: Peer())
    out = CliRunner().invoke(app, ["sweep", "brief", scope, "--channel", "private-list",
                                   "--claim"])
    assert out.exit_code == 0, out.output
    assert asked == []
    assert next(c for c in channels(store, scope) if c["name"] == "private-list")["claimed_by"]


# ------------------------------------------------------------- the report in


def test_a_run_leaves_what_the_next_prompt_starts_from(store, schema, world):
    """The loop: record a run, and the next prompt carries what it left."""
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    out = sweep_record(store, schema, scope, {
        "researcher": "deep",
        "report": "# Findings\n\nAlder is at 240 MW ...\n\n## WHERE I LOOKED\n...",
        "checked": [{"channel": "local-press",
                     "note": "Loma Ledger read in full; the Ash County paper is paywalled"}],
        "outcomes": [{"entity": sites["Birch"], "property": "status",
                      "outcome": "unreachable", "note": "city minutes behind a bot wall"}],
        "leads": [{"text": "A Kilbrae SPV filed in Hollis County; not followed",
                   "url": "https://register.example/hollis"}],
        "lessons": [{"channel": "local-press", "kind": "trap",
                     "text": "The Ash County Courier blocks automated reads"}],
    })
    assert out["outcomes"] == {"unreachable": 1}
    assert out["report"] and len(out["leads"]) == 1 and len(out["lessons"]) == 1
    row = store.db.execute("SELECT report FROM sweeps WHERE id=?", (out["sweep_id"],)).fetchone()
    assert row["report"].startswith("# Findings")
    merge(store, all_=True, schema=schema, policy="auto")

    text = prompt(store, schema, scope)
    assert "last run: Loma Ledger read in full" in text
    assert "trap: The Ash County Courier blocks automated reads" in text
    assert "A Kilbrae SPV filed in Hollis County" in text
    tried = text.split("ALREADY TRIED —")[-1]
    assert "Birch Campus — status: unreachable" in tried
    assert "city minutes behind a bot wall" in tried
    # and the entity's own brief says so, without counting it as attention
    b = build_brief(store, schema, sites["Birch"])
    assert "tried:" in render_brief(b, schema) and brief_json(b)["tried"][0]["property"] == "status"


def test_a_search_that_found_nothing_holds_the_task_back(store, schema, world):
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    with_a_gap(store, schema, sites)
    before = {(t["entity"], t["property"]) for t in research_prompt(store, schema, scope)["tasks"]}
    target = (sites["Alder"], "status")
    assert target in before
    sweep_record(store, schema, scope, {"outcomes": [
        {"entity": target[0], "property": target[1], "outcome": "nothing_newer",
         "note": "county site and the Ledger: nothing since June"}]})
    p = research_prompt(store, schema, scope)
    assert target not in {(t["entity"], t["property"]) for t in p["tasks"]}
    assert p["held_back"] == 1


def test_a_cited_page_is_fetched_when_recording_may(store, schema, world, tmp_path, monkeypatch):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    monkeypatch.setattr(fetching, "READER", lambda url, t, m: f"<p>{PAGE}</p>")
    doc = {"url": "https://press.example/abatement", "source_type": "reporting",
           "published_at": "2026-04-14",
           "mentions": [{"entity_text": "Alder Campus", "type": "data_center",
                         "locator": "para. 2", "property": "it_power_mw", "value": "240",
                         "quote": "Alder Campus will reach 240 MW"}]}
    # off: the page is not read, and says what to set
    off = sweep_record(store, schema, scope, {"documents": [doc]}, cfg=config(tmp_path))
    assert "fetch: record" in off["documents"][0]["error"]
    # `fetch: record` reads it for the recorder, and nothing else
    cfg = config(tmp_path, fetch="record")
    out = sweep_record(store, schema, scope, {"documents": [doc]}, cfg=cfg)
    [d] = out["documents"]
    assert d.get("fetched") and d["staged"]["claim"] == 1
    with pytest.raises(fetching.FetchError, match="fetching is off"):
        fetching.fetch("https://press.example/abatement", cfg)


def test_a_page_that_cannot_be_read_is_a_search_that_came_up_empty(store, schema, world,
                                                                   tmp_path, monkeypatch):
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)

    def blocked(url, t, m):
        raise fetching.FetchError(f"{url} returned 403. Many sources refuse automated requests")

    monkeypatch.setattr(fetching, "READER", blocked)
    out = sweep_record(store, schema, scope, {"documents": [{
        "url": "https://courier.example/birch", "source_type": "reporting",
        "mentions": [{"entity_text": "Birch Campus", "type": "data_center", "locator": "p1",
                      "property": "status", "value": "construction",
                      "quote": "work has begun"}]}]}, cfg=config(tmp_path, fetch="record"))
    assert "403" in out["documents"][0]["error"]
    assert out["outcomes"] == {"unreachable": 1}
    tried = build_brief(store, schema, sites["Birch"]).tried
    assert tried[0]["outcome"] == "unreachable" and "courier.example" in tried[0]["note"]


def test_a_lesson_and_a_new_channel_travel_with_a_shared_scope(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    sweep_record(store, schema, scope, {
        "new_channels": [{"name": "utility-board", "kind": "register",
                          "how": "the co-op board's monthly minutes"}],
        "checked": [{"channel": "utility-board", "note": "minutes since January read"}],
        "lessons": [{"channel": "utility-board", "kind": "playbook",
                     "text": "Minutes are posted a month late; read the agenda packet"},
                    {"channel": "utility-board", "kind": "playbook",
                     "text": "Minutes are posted a month late; read the agenda packet"}]})
    ch = next(c for c in channels(store, scope) if c["name"] == "utility-board")
    assert len(ch["lessons"]) == 1 and ch["last_note"] == "minutes since January read"
    doc = scope_doc(store, scope)
    shared = next(c for c in doc["channels"] if c["name"] == "utility-board")
    assert shared["lessons"][0]["text"].startswith("Minutes are posted")
    # a refresh of the channel's template keeps what was learnt
    channel_add(store, scope, "utility-board", kind="register", how="new how")
    ch = next(c for c in channels(store, scope) if c["name"] == "utility-board")
    assert ch["lessons"] and ch["how"] == "new how"
    assert "LEARNT SINCE" in render_sweep_brief(sweep_brief(store, schema, scope,
                                                            "utility-board"))


def test_a_local_channels_lesson_stays_here(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    channel_add(store, scope, "private-list", kind="list", local_only=True)
    sweep_record(store, schema, scope, {"lessons": [
        {"channel": "private-list", "kind": "trap", "text": "rows 4-9 are duplicates"}]})
    assert "private-list" not in json.dumps(scope_doc(store, scope))
    assert "rows 4-9" not in prompt(store, schema, scope)


def test_a_record_is_checked_whole_before_anything_is_written(store, schema, world):
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    n = store.db.execute("SELECT COUNT(*) FROM sweeps").fetchone()[0]
    for bad, why in (({"lessons": [{"channel": "gossip", "kind": "trap", "text": "x"}]},
                      "not a channel"),
                     ({"lessons": [{"channel": "newsroom", "kind": "hunch", "text": "x"}]},
                      "playbook, trap"),
                     ({"outcomes": [{"entity": sites["Alder"], "property": "status",
                                     "outcome": "gave_up"}]}, "outcome"),
                     ({"leads": [{"text": "x", "entity": "Nowhere Campus"}]}, "no entity"),
                     ({"new_channels": [{"name": "x", "kind": "rumour-mill"}]}, "kind")):
        with pytest.raises((WriteError, ValueError), match=why):
            sweep_record(store, schema, scope, {"checked": [{"channel": "newsroom"}], **bad})
    assert store.db.execute("SELECT COUNT(*) FROM sweeps").fetchone()[0] == n


def test_old_results_still_record(store, schema, world):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    out = sweep_record(store, schema, scope, {
        "checked": [{"channel": "local-press"}],
        "documents": [{"url": "https://press.example/a", "source_type": "reporting",
                       "text": PAGE, "mentions": [{
                           "entity_text": "Alder Campus", "type": "data_center",
                           "locator": "para. 2", "property": "it_power_mw", "value": "240",
                           "quote": "Alder Campus will reach 240 MW"}]}]})
    assert out["documents"][0]["staged"]["claim"] == 1
    assert out["outcomes"] == {} and out["leads"] == [] and not out["report"]


def test_a_lead_about_a_member_shows_with_its_name(store, schema, world):
    org, sites, e = world
    scope = scope_with_channels(store, schema, org)
    defer(store, text="The Birch permit PDF was not read", reason="unread_source",
          entity_id=sites["Birch"])
    merge(store, all_=True, schema=schema, policy="auto")
    assert "Birch Campus: The Birch permit PDF was not read" in prompt(store, schema, scope)


# ------------------------------------------------------------------ surfaces


def test_cli_and_mcp_give_the_same_prompt(store, schema, world, tmp_path):
    org, _, _ = world
    scope = scope_with_channels(store, schema, org)
    out = CliRunner().invoke(app, ["sweep", "brief", scope])
    assert out.exit_code == 0, out.output
    via_mcp = handle_read("sweep_brief", set=scope)
    assert via_mcp["ok"] and via_mcp["text"] == out.output.rstrip("\n")
    path = tmp_path / "prompt.md"
    written = CliRunner().invoke(app, ["sweep", "brief", scope, "--out", str(path)])
    assert written.exit_code == 0 and path.read_text().startswith("RESEARCH BRIEF")
    # a channel still gives that channel's brief
    assert "Sweep one channel" in handle_read("sweep_brief", set=scope,
                                              channel="newsroom")["text"]


def test_mcp_records_a_run(store, schema, world):
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    out = handle_write("sweep_record", scope=scope, results={
        "checked": [{"channel": "newsroom", "note": "all 12 posts read"}],
        "leads": [{"text": "a post names a site in Hollis", "entity": sites["Alder"]}]})
    assert out["ok"] and len(out["leads"]) == 1, out


def test_a_proposal_waiting_for_review_is_not_sent_out_again(store, schema, world):
    """A run found it and a person has not decided yet: the next run is told it is
    waiting, rather than sent to find it again."""
    org, sites, _ = world
    scope = scope_with_channels(store, schema, org)
    with_a_gap(store, schema, sites)
    sweep_record(store, schema, scope, {"documents": [{
        "url": "https://press.example/abatement", "source_type": "reporting", "text": PAGE,
        "mentions": [{"entity_text": "Alder Campus", "type": "data_center", "locator": "p2",
                      "property": "it_power_mw", "value": "240",
                      "quote": "Alder Campus will reach 240 MW"}]}]})
    from analects.core.sources import add_event
    from analects.core.writes import add_claim
    ev, _, _ = add_event(store, schema.source_types, url="https://county.example/alder",
                         source_type="official_record", locator="minutes",
                         quote="site work on the Alder campus began",
                         text="The engineer said site work on the Alder campus began in July.",
                         published_at="2026-08-04")
    add_claim(store, schema, entity_id=sites["Alder"], prop="status", raw="construction",
              from_event=ev.id, valid_from="2026-07")          # staged, not merged
    p = research_prompt(store, schema, scope)
    assert (sites["Alder"], "status") not in {(t["entity"], t["property"]) for t in p["tasks"]}
    text = render_research_prompt(p)
    assert "waiting for review" in text
    assert "Alder Campus — status: construction from 2026-07 (county.example)" in text
