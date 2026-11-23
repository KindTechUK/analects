"""Slice 21: every changeset says who staged it (D47b).

Until this slice every write from everyone went into one global changeset. When
one person handed a brief to each of several researcher agents, their work came
back as one pile: `analects review` could not show what the TDLR agent did apart from
the press agent, and a bad agent's work could not be dropped as a unit. An import
could even merge rows a person had staged by hand, because they shared the pile.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.review import build_review, render_review
from analects.core.scopes import channels_from_pack, sweep_record
from analects.core.sources import add_event
from analects.core.store import open_store
from analects.core.trace import render_trace, trace
from analects.core.who import WhoError, matches, whoami
from analects.core.writes import WriteError, add_claim, add_entity, merge, reject, reject_from
from analects.mcp.server import handle_read, handle_review, handle_write
from tests.unit.test_scopes import PAGE, kilbrae, world          # noqa: F401


def as_(store, spec):
    store.who = whoami(spec)
    return store


def claim(store, schema, entity, value, quote):
    ev, _, _ = add_event(store, schema.source_types, url="https://kilbrae.example/news",
                         source_type="press_release", locator="p.1", quote=quote,
                         text=PAGE, published_at="2026-06-09")
    return add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw=value,
                     from_event=ev.id).id


def owner(store, row_id):
    table, row = store.find_staged(row_id)
    cs = store.get("changesets", row.changeset_id)
    return cs.contributor, cs.agent, cs.mode


# ------------------------------------------------------------------ who you are


def test_who_is_resolved_flag_then_env_then_config_then_user(monkeypatch, tmp_path):
    config = tmp_path / "analects.yaml"
    monkeypatch.setenv("ANALECTS_CONFIG", str(config))
    monkeypatch.delenv("ANALECTS_AS", raising=False)
    monkeypatch.delenv("ANALECTS_MODE", raising=False)
    monkeypatch.setenv("USER", "osuser")
    assert (whoami().handle, whoami().source) == ("osuser", "user")
    config.write_text("me: ada\n")
    assert (whoami().handle, whoami().source) == ("ada", "config")
    monkeypatch.setenv("ANALECTS_AS", "ada/tdlr")
    w = whoami()
    assert (w.handle, w.agent, w.mode, w.source) == ("ada", "tdlr", "assisted", "env")
    assert str(whoami("cy")) == "cy" and whoami("cy").mode == "human"


def test_naming_only_the_agent_keeps_your_handle(monkeypatch, tmp_path):
    monkeypatch.setenv("ANALECTS_CONFIG", str(tmp_path / "analects.yaml"))
    (tmp_path / "analects.yaml").write_text("me: ada\n")
    assert str(whoami("/press")) == "ada/press"


def test_mcp_names_an_unnamed_agent(monkeypatch):
    monkeypatch.setenv("ANALECTS_AS", "ada")
    assert str(whoami(surface="mcp")) == "ada/mcp"


@pytest.mark.parametrize("spec", ["Ada L", "a/b/c", "ada/tdlr agent", "-x"])
def test_a_malformed_name_is_refused(spec):
    with pytest.raises(WhoError):
        whoami(spec)


def test_a_mode_must_be_one_of_three():
    with pytest.raises(WhoError, match="mode must be one of"):
        whoami("ada", mode="rogue")


def test_a_spec_matches_a_person_or_an_agent():
    assert matches("ada", "ada", "tdlr") and matches("ada", "ada", None)
    assert matches("ada/tdlr", "ada", "tdlr") and not matches("ada/tdlr", "ada", "press")
    assert matches("/tdlr", "ada", "tdlr") and not matches("grace", "ada", "tdlr")


# ------------------------------------------------------------------ changesets


def test_two_agents_stage_into_two_changesets(store, schema, world):
    _, sites, _ = world
    a = claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240",
              "Kilbrae Compute develops the Alder campus in Texas")
    b = claim(as_(store, "tester/press"), schema, sites["Birch"], "100",
              "Kilbrae has five contracted campuses")
    a2 = claim(as_(store, "tester/tdlr"), schema, sites["Birch"], "120",
               "the Birch campus in Missouri")
    assert owner(store, a) == ("tester", "tdlr", "assisted")
    assert owner(store, b) == ("tester", "press", "assisted")
    assert store.find_staged(a)[1].changeset_id == store.find_staged(a2)[1].changeset_id
    assert store.find_staged(a)[1].changeset_id != store.find_staged(b)[1].changeset_id


def test_a_changeset_closes_when_decided_and_the_next_write_opens_another(
        store, schema, world):
    _, sites, _ = world
    first = claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240",
                  "Kilbrae Compute develops the Alder campus in Texas")
    cs = store.find_staged(first)[1].changeset_id
    merge(store, all_=True, schema=schema, policy="auto")
    assert store.get("changesets", cs).status == "closed"
    second = claim(store, schema, sites["Birch"], "100", "Kilbrae has five contracted campuses")
    assert store.find_staged(second)[1].changeset_id != cs


def test_a_declared_changeset_stays_open_until_it_holds_work(store, schema, world):
    _, sites, _ = world
    started = as_(store, "tester/tdlr").start_changeset("sweep kilbrae: tdlr", "kilbrae-sites")
    merge(store, all_=True, schema=schema, policy="auto")      # nothing of ours yet
    assert store.get("changesets", started["id"]).status == "open"
    c = claim(store, schema, sites["Alder"], "240",
              "Kilbrae Compute develops the Alder campus in Texas")
    assert store.find_staged(c)[1].changeset_id == started["id"]


# ------------------------------------------------------------ one agent's work


def test_merge_from_lands_one_agent_and_leaves_the_other(store, schema, world):
    _, sites, _ = world
    a = claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240",
              "Kilbrae Compute develops the Alder campus in Texas")
    b = claim(as_(store, "tester/press"), schema, sites["Birch"], "100",
              "Kilbrae has five contracted campuses")
    merge(as_(store, "tester"), schema=schema, from_="tester/tdlr", actor="user")
    assert store.get("claims", a).status == "merged"
    assert store.get("claims", b).status == "staged"


def test_merge_from_still_applies_the_policy(store, schema, world):
    """A contributor's new entity waits for a person, as in any bulk merge."""
    org, _, e = world
    site = add_entity(as_(store, "tester/press"), schema, type_name="data_center",
                      fields={"name": "Grove Pad", "country": "US", "region": "TX",
                              "status": "announced"}, edges={"developer": org},
                      from_event=e, rejected_candidates="none").id
    counts = merge(as_(store, "tester"), schema=schema, from_="tester/press")
    assert store.get("entities", site).status == "staged"
    assert counts.get("held for review")


def test_merge_from_brings_an_event_another_agent_staged(store, schema, world):
    """Two agents quoting one passage share one event (D15). Landing the second
    agent's claim must land the event too, or a merged claim cites a staged one."""
    _, sites, _ = world
    quote = "Kilbrae has five contracted campuses"
    claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240", quote)
    b = claim(as_(store, "tester/press"), schema, sites["Birch"], "100", quote)
    merge(as_(store, "tester"), schema=schema, from_="/press", policy="auto")
    assert store.get("claims", b).status == "merged"
    assert store.get("events", store.get("claims", b).event_id).status == "merged"


def test_reject_from_drops_one_agent_and_says_when_it_reached_another(
        store, schema, world):
    _, sites, _ = world
    quote = "Kilbrae has five contracted campuses"
    a = claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240", quote)
    b = claim(as_(store, "tester/press"), schema, sites["Birch"], "100", quote)
    counts = reject_from(as_(store, "tester"), "tester/tdlr", "misread the release",
                         actor="user")
    assert store.get("claims", a).status == "rejected"
    # press's claim cites the event tdlr staged, so it cannot stand without it
    assert store.get("claims", b).status == "rejected"
    assert counts["from other contributors"] == 1
    assert store.reviews(a)[0].why == "misread the release"
    assert (store.reviews(a)[0].contributor, store.reviews(a)[0].agent) == ("tester", None)


def test_from_names_someone_who_staged_nothing(store, schema, world):
    with pytest.raises(WriteError, match="nothing has been staged by 'nobody'"):
        merge(store, schema=schema, from_="nobody")


# ---------------------------------------------------------- imports and sweeps


def test_an_import_does_not_merge_what_a_person_staged(store, schema, world):
    """The bug slice 21 found in two goldens: an import merged its changeset, and
    its changeset was everyone's, so a person's staged rows landed with it."""
    from pathlib import Path
    from analects.core.importers import run_import
    _, sites, _ = world
    mine = claim(store, schema, sites["Alder"], "240",
                 "Kilbrae Compute develops the Alder campus in Texas")
    src = Path(__file__).resolve().parents[1] / "golden" / "sources" / "neso" / "tec-apatura.json"
    result = run_import(store, schema, "neso-tec", str(src), published_at="2026-09-22")
    assert store.get("claims", mine).status == "staged"
    cs = store.get("changesets", result.changeset_id)
    assert cs.label == "import neso-tec" and cs.status == "closed"


def test_a_named_researcher_stages_its_documents_as_itself(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    channels_from_pack(store, schema, "kilbrae-sites")
    out = sweep_record(store, schema, "kilbrae-sites", {
        "researcher": "press", "checked": [{"channel": "local-press"}],
        "documents": [{"url": "https://kilbrae.example/news", "source_type": "reporting",
                       "text": PAGE, "mentions": [{
                           "entity_text": "Alder Campus", "type": "data_center",
                           "property": "status", "value": "permitted", "locator": "p.1",
                           "quote": "Kilbrae Compute develops the Alder campus in Texas"}]}]})
    assert out["documents"][0].get("staged"), out
    [cs] = [c for c in store.changeset_list(spec="tester/press")]
    assert cs["intent"] == "sweep kilbrae-sites: local-press"
    assert cs["scope"] == "kilbrae-sites" and cs["staged"] >= 1
    sweep = store.query("SELECT * FROM sweeps")[0]
    assert (sweep.contributor, sweep.agent) == ("tester", "press")


def test_the_brief_tells_the_researcher_its_name(store, schema, world):
    from analects.core.scopes import sweep_brief
    org, _, _ = world
    kilbrae(store, schema, org)
    channels_from_pack(store, schema, "kilbrae-sites")
    assert sweep_brief(store, schema, "kilbrae-sites", "tdlr")["results_shape"][
        "researcher"] == "tdlr"


# ---------------------------------------------------------------- migration


def test_a_schema_6_database_migrates_to_the_current_one(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('schema_version', '6');
        CREATE TABLE changesets (id TEXT PRIMARY KEY, label TEXT, status TEXT NOT NULL,
                                 opened_at TEXT NOT NULL, closed_at TEXT);
        INSERT INTO changesets VALUES ('cs_OLD', NULL, 'open', '2026-01-01', NULL);
    """)
    db.commit()
    db.close()
    store = open_store(path)
    first = store.instance_id()
    assert store.get("changesets", "cs_OLD").contributor is None
    [old] = store.changeset_list()
    assert old["by"] is None and old["status"] == "open"
    store.close()
    again = open_store(path)
    assert again.instance_id() == first
    from analects.core.store import SCHEMA_VERSION
    assert again.db.execute("SELECT value FROM meta WHERE key='schema_version'"
                            ).fetchone()[0] == str(SCHEMA_VERSION)


# ------------------------------------------------------------------- reading


def test_review_and_trace_say_who(store, schema, world):
    _, sites, _ = world
    as_(store, "tester/tdlr").start_changeset("sweep kilbrae: tdlr")
    c = claim(store, schema, sites["Alder"], "240",
              "Kilbrae Compute develops the Alder campus in Texas")
    text = render_review(store, build_review(store, schema))
    assert "tester/tdlr (assisted)  “sweep kilbrae: tdlr”" in text
    reject(as_(store, "tester"), c, "wrong site", actor="user", surface="cli")
    t = trace(store, schema, sites["Alder"], "it_power_mw")
    [row] = [x for x in t["claims"] if x["claim_id"] == c]
    assert row["staged_by"]["by"] == "tester/tdlr"
    rendered = render_trace(t)
    assert "by tester/tdlr (assisted) in" in rendered
    assert "rejected" in rendered and "by tester (user) via cli" in rendered


def test_cli_and_mcp_agree_on_who_and_on_one_agents_work(store, schema, world):
    _, sites, _ = world
    claim(as_(store, "tester/tdlr"), schema, sites["Alder"], "240",
          "Kilbrae Compute develops the Alder campus in Texas")
    claim(as_(store, "tester/press"), schema, sites["Birch"], "100",
          "Kilbrae has five contracted campuses")
    runner = CliRunner()
    cli = json.loads(runner.invoke(app, ["--as", "tester/tdlr", "whoami", "--json"]).output)
    mcp = handle_read("whoami", who="tester/tdlr")
    assert cli["as"] == mcp["as"] == "tester/tdlr"
    assert cli["open_changeset"]["id"] == mcp["open_changeset"]["id"]

    cli_review = json.loads(runner.invoke(app, ["review", "--from", "/press", "--json"]).output)
    mcp_review = handle_review("list", staged_by="/press")
    assert [r["changeset"] for r in cli_review] == \
        [r["changeset"] for r in mcp_review["changesets"]]
    assert cli_review[0]["by"]["agent"] == "press"

    out = runner.invoke(app, ["reject", "--from", "tester/press", "--why", "off scope"])
    assert out.exit_code == 0, out.output
    assert handle_review("list", staged_by="/press")["changesets"] == []
    assert handle_write("changeset_start", who="tester/tdlr",
                        intent="tdlr, second pass")["changeset"]["intent"] == \
        "tdlr, second pass"


def test_the_cli_refuses_a_bad_name_before_doing_anything(store):
    out = CliRunner().invoke(app, ["--as", "Not A Name", "whoami"])
    assert out.exit_code == 1 and "is not a name" in out.output


def test_reject_needs_an_id_or_a_contributor_not_both(store):
    runner = CliRunner()
    assert runner.invoke(app, ["reject"]).exit_code == 1
    assert runner.invoke(app, ["reject", "cl_X", "--from", "tester"]).exit_code == 1
