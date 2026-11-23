"""Slice 18: scopes and sweeps — keeping a population complete (D45).

Found checking one developer's projects against an outside list: ten of eighteen
were missing. Three had been excluded on purpose ("US only") and nothing said so;
four were in places nobody had looked (the company's own newsroom, county
tax-break votes, small local papers); and there was no way to say "we believe the
set is N". Invented names throughout (D29b).
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.relations import add_relation
from analects.core.scopes import (add_coverage, anchor_members, candidate_add, candidate_list,
                            candidate_resolve, channel_add, channels, channels_from_pack,
                            coverage_rows, render_sweep_plan, scope_add, scope_members,
                            sweep_plan, sweep_record)
from analects.core.sources import add_event
from analects.core.store import Store
from analects.core.writes import WriteError, add_entity, merge
from analects.mcp.server import handle_read, handle_write

PAGE = ("Kilbrae Compute develops the Alder campus in Texas, the Birch campus in "
        "Missouri and the Cedar campus in Alberta. Kilbrae has five contracted campuses. "
        "The Dunmore site is operated by Kilbrae Compute.")


def event(store, schema, quote):
    ev, _, _ = add_event(store, schema.source_types, url="https://kilbrae.example/news",
                         source_type="press_release", locator="p.1", quote=quote,
                         text=PAGE, published_at="2026-06-09")
    return ev.id


@pytest.fixture
def world(store, schema):
    """Kilbrae, three sites it develops, one it operates, one it has left."""
    e = event(store, schema, "Kilbrae Compute develops the Alder campus in Texas")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Kilbrae Compute", "type": "company"},
                     from_event=e, rejected_candidates="none").id
    sites = {}
    for name, country, region, county in (("Alder", "US", "TX", "Loma County"),
                                          ("Birch", "US", "MO", "Ash County"),
                                          ("Cedar", "CA", "AB", None)):
        fields = {"name": f"{name} Campus", "country": country, "region": region,
                  "status": "announced"}
        if county:
            fields["county"] = county
        sites[name] = add_entity(store, schema, type_name="data_center", fields=fields,
                                 edges={"developer": org}, from_event=e,
                                 rejected_candidates=",".join(sites.values()) or "none").id
    sites["Dunmore"] = add_entity(store, schema, type_name="data_center",
                                  fields={"name": "Dunmore Site", "country": "US",
                                          "region": "TX", "status": "announced"},
                                  edges={"operator": org}, from_event=e,
                                  rejected_candidates=",".join(sites.values())).id
    sites["Elm"] = add_entity(store, schema, type_name="data_center",
                              fields={"name": "Elm Park", "country": "US", "region": "WY",
                                      "status": "announced"},
                              from_event=e, rejected_candidates=",".join(sites.values())).id
    add_relation(store, schema, subject=sites["Elm"], edge="developer", object_=org,
                 from_event=e)
    add_relation(store, schema, subject=sites["Elm"], edge="developer", object_=org,
                 from_event=e, retract=True)
    merge(store, all_=True, schema=schema, policy="auto")
    return org, sites, e


def kilbrae(store, schema, org, **kw):
    return scope_add(store, schema, "kilbrae-sites", type_name="data_center",
                     anchor=org, anchor_edges=["developer", "operator"],
                     criteria="campuses Kilbrae develops or operates", **kw)


# -------------------------------------------------------------- membership


def test_members_hold_a_current_edge_to_the_anchor(store, schema, world):
    org, sites, _ = world
    kilbrae(store, schema, org)
    members, _ = scope_members(store, schema, "kilbrae-sites")
    assert set(members) == {sites[n] for n in ("Alder", "Birch", "Cedar", "Dunmore")}
    assert sites["Elm"] not in members, "a withdrawn developer is not a member"


def test_the_anchor_edge_can_point_either_way(store, schema, world):
    """The organisations a site names as its operator: the edge points FROM the
    anchor, not to it."""
    org, sites, _ = world
    assert anchor_members(store, schema, sites["Dunmore"], "organisation",
                          ["operator"]) == [org]


def test_a_machine_exclusion_holds_members_out_and_says_which_rule(store, schema, world):
    org, sites, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US", "orbital: no site"])
    members, excluded = scope_members(store, schema, "kilbrae-sites")
    assert sites["Cedar"] not in members
    assert excluded == [(sites["Cedar"], "country!=US")]


def test_a_watchlist_is_a_scope_with_no_criteria(store, schema, world):
    org, sites, _ = world
    kilbrae(store, schema, org)
    result = CliRunner().invoke(app, ["brief", "--set", "kilbrae-sites"])
    assert result.exit_code == 0, result.output
    assert "Alder Campus" in result.output and "Elm Park" not in result.output


# -------------------------------------------------------------- candidates


def test_a_candidate_that_is_a_member_is_matched(store, schema, world):
    org, sites, _ = world
    kilbrae(store, schema, org)
    c = candidate_add(store, schema, "kilbrae-sites", "Alder Campus")
    assert (c["disposition"], c["entity_id"]) == ("matched", sites["Alder"])


def test_a_candidate_under_a_machine_rule_is_excluded_by_it(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US"])
    c = candidate_add(store, schema, "kilbrae-sites", "Fir Energy Park",
                      fields={"country": "CA"})
    assert (c["disposition"], c["rule"]) == ("excluded", "country!=US")


def test_nothing_is_rediscovered(store, schema, world):
    """An unsourced candidate stays unsourced; an open one is the same one."""
    org, _, _ = world
    kilbrae(store, schema, org)
    first = candidate_add(store, schema, "kilbrae-sites", "Grove Pad")
    again = candidate_add(store, schema, "kilbrae-sites", "grove  pad")
    assert again["id"] == first["id"] and again["seen_before"]
    candidate_resolve(store, schema, first["id"], "unsourced",
                      why="no document names it")
    third = candidate_add(store, schema, "kilbrae-sites", "Grove Pad")
    assert third["disposition"] == "unsourced" and third["seen_before"]
    assert len(candidate_list(store, "kilbrae-sites")) == 1


def test_an_exclusion_must_cite_a_rule_of_the_scope(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org, exclusions=["orbital: no site"])
    c = candidate_add(store, schema, "kilbrae-sites", "Orbit One")
    with pytest.raises(WriteError, match="must name one of this scope's rules"):
        candidate_resolve(store, schema, c["id"], "excluded", rule="too small", why="x")
    with pytest.raises(WriteError, match="needs --why"):
        candidate_resolve(store, schema, c["id"], "excluded", rule="orbital: no site")
    done = candidate_resolve(store, schema, c["id"], "excluded",
                             rule="orbital: no site", why="a satellite")
    assert done["disposition"] == "excluded"


def test_dispositions_are_appended_not_overwritten(store, schema, world):
    org, sites, _ = world
    kilbrae(store, schema, org)
    c = candidate_add(store, schema, "kilbrae-sites", "Hazel Yard")
    candidate_resolve(store, schema, c["id"], "unsourced", why="nothing found in June")
    candidate_resolve(store, schema, c["id"], "added", entity=sites["Birch"])
    rows = store.query("SELECT * FROM dispositions WHERE candidate_id=?", (c["id"],))
    assert [r.disposition for r in rows] == ["unsourced", "added"]


# ------------------------------------------------------------------ sweeps


def test_a_sweep_sets_when_a_channel_is_next_due(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    channel_add(store, "kilbrae-sites", "newsroom", kind="newsroom", cadence_days=14)
    channel_add(store, "kilbrae-sites", "trackers", kind="tracker", cadence_days=30)
    assert all(c["due"] for c in channels(store, "kilbrae-sites"))
    sweep_record(store, schema, "kilbrae-sites",
                 {"checked": [{"channel": "newsroom"}], "candidates": []})
    due = {c["name"]: c["due"] for c in channels(store, "kilbrae-sites")}
    assert due == {"newsroom": False, "trackers": True}
    later = date.today() + timedelta(days=15)
    assert all(c["due"] for c in channels(store, "kilbrae-sites", on=later))


def test_a_sweep_refuses_a_channel_the_scope_does_not_have(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    with pytest.raises(WriteError, match="is not a channel of"):
        sweep_record(store, schema, "kilbrae-sites",
                     {"checked": [{"channel": "rumour-mill"}]})


def test_a_local_only_channel_marks_its_candidates(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    channel_add(store, "kilbrae-sites", "private-list", kind="list", local_only=True)
    out = sweep_record(store, schema, "kilbrae-sites",
                       {"checked": [{"channel": "private-list"}],
                        "candidates": [{"name": "Juniper", "channel": "private-list"}]})
    assert out["candidates"][0]["local_only"]


def test_the_pack_says_where_to_look_and_the_scope_fills_it_in(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    added = channels_from_pack(store, schema, "kilbrae-sites")["added"]
    assert {"newsroom", "tax-abatements", "local-press"} <= set(added)
    by = {c["name"]: c for c in channels(store, "kilbrae-sites")}
    assert "Kilbrae Compute" in by["newsroom"]["how"]
    assert "Loma County" in by["tax-abatements"]["how"]
    assert by["epoch"]["role"] == "evidence"


# ---------------------------------------------------------------- coverage


def test_coverage_is_cited_staged_and_shows_the_gap(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org)
    e = event(store, schema, "Kilbrae has five contracted campuses.")
    cv = add_coverage(store, schema, scope="kilbrae-sites", count=5, from_event=e,
                      qualifier="contracted campuses")
    assert coverage_rows(store, "kilbrae-sites") == []          # staged, not merged
    merge(store, all_=True, schema=schema,
          cfg=Config({**DEFAULT_CONFIG, "write_policy": "confirm"}), actor="agent")
    [row] = coverage_rows(store, "kilbrae-sites")
    assert row["count"] == 5 and row["quote"] == "Kilbrae has five contracted campuses."
    assert store.reviews(cv.id)[0].via == "policy"
    plan = sweep_plan(store, schema, "kilbrae-sites")
    assert plan["coverage"][0]["gap"] == 1                      # 5 stated, 4 members
    assert "at least 1 not found" in render_sweep_plan(plan)


def test_rejecting_the_event_takes_its_coverage_with_it(store, schema, world):
    from analects.core.writes import reject
    org, _, _ = world
    kilbrae(store, schema, org)
    e2, _, _ = add_event(store, schema.source_types, url="https://other.example/x",
                         source_type="reporting", locator="p.2",
                         quote="Kilbrae has five contracted campuses.", text=PAGE)
    cv = add_coverage(store, schema, scope="kilbrae-sites", count=5, from_event=e2.id)
    reject(store, e2.id, "wrong document", actor="user")
    assert store.get("coverage", cv.id).status == "rejected"


# ------------------------------------------------------------- the surfaces


def test_the_plan_is_the_same_on_every_surface(store, schema, world):
    org, _, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US"])
    channel_add(store, "kilbrae-sites", "newsroom", kind="newsroom", cadence_days=14)
    core = sweep_plan(store, schema, "kilbrae-sites")
    cli = CliRunner().invoke(app, ["sweep", "plan", "kilbrae-sites", "--json"])
    assert cli.exit_code == 0, cli.output
    assert json.loads(cli.output) == json.loads(json.dumps(core))
    mcp = handle_read("sweep_plan", set="kilbrae-sites")
    assert mcp["ok"] and mcp["text"] == render_sweep_plan(core)


def test_mcp_can_run_a_whole_sweep(store, schema, world):
    org, sites, _ = world
    assert handle_write("scope_add", name="k2", type="data_center", anchor=org,
                        anchor_edges=["developer"], exclusions=["country!=US"])["ok"]
    assert handle_write("channels_from_pack", scope="k2")["ok"]
    out = handle_write("sweep_record", scope="k2",
                       results={"checked": [{"channel": "newsroom"}],
                                "candidates": [{"name": "Birch Campus",
                                                "channel": "newsroom"},
                                               {"name": "Kestrel", "channel": "newsroom"}]})
    assert out["ok"], out
    open_ = handle_read("candidates", set="k2", open_only=True)["candidates"]
    assert [c["name"] for c in open_] == ["Kestrel"]
    done = handle_write("candidate_resolve", id=open_[0]["id"], disposition="unsourced",
                        why="nothing names it")
    assert done["ok"] and done["candidate"]["decided_by"] == "agent via mcp"


def test_a_schema_5_graph_gains_scopes_without_losing_a_watchlist(tmp_path, store, schema,
                                                                  world):
    org, _, _ = world
    CliRunner().invoke(app, ["watch", "add", "old", "--type", "data_center",
                             "--where", "region=TX"])
    path = store.path
    for table in ("coverage", "channels", "sweeps", "candidates", "dispositions"):
        store.db.execute(f"DROP TABLE {table}")
    for col in ("anchor", "anchor_edges", "criteria", "exclusions"):
        store.db.execute(f"ALTER TABLE watchlists DROP COLUMN {col}")
    store.db.commit()
    store.close()
    again = Store(path)
    cols = {r["name"] for r in again.db.execute("PRAGMA table_info(watchlists)")}
    assert {"anchor", "criteria", "exclusions"} <= cols
    assert again.query("SELECT name FROM watchlists WHERE name='old'")
    again.close()


def test_the_researcher_can_say_which_member_it_is(store, schema, world):
    """A newsroom post names a site in its own words; no resolver matches that,
    but the researcher who read it can — and a name that is not a member is
    left open rather than trusted."""
    org, sites, _ = world
    kilbrae(store, schema, org)
    channel_add(store, "kilbrae-sites", "newsroom", kind="newsroom")
    out = sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": "newsroom"}],
        "candidates": [{"name": "the new campus near Loma", "channel": "newsroom",
                        "member": "Alder Campus"},
                       {"name": "the Elm project", "channel": "newsroom",
                        "member": "Elm Park"}]})
    first, second = out["candidates"]
    assert (first["disposition"], first["entity_id"]) == ("matched", sites["Alder"])
    assert "researcher identified" in first["why"]
    assert second["disposition"] == "open", "Elm is not a current member"


def test_a_channel_that_only_applies_somewhere_is_skipped_and_says_why(store, schema, world):
    """The Texas registers are not channels for a scope whose members are not in
    Texas — and "skipped" has to be visible, or it looks like they were checked."""
    org, sites, _ = world
    scope_add(store, schema, "kilbrae-ab", type_name="data_center", anchor=org,
              anchor_edges=["developer"], where=["country=CA"])
    out = channels_from_pack(store, schema, "kilbrae-ab")
    assert "tdlr" not in out["added"] and "newsroom" in out["added"]
    assert any(s["channel"] == "tdlr" and "region=TX" in s["why"] for s in out["skipped"])
    # the same pack, a scope with a Texas member: the register applies
    kilbrae(store, schema, org)
    assert "tdlr" in channels_from_pack(store, schema, "kilbrae-sites")["added"]


def test_an_open_candidate_can_bring_a_channel_into_play(store, schema, world):
    """Nothing is in Texas yet, but a candidate says one might be: the register
    becomes worth checking before the site is a member."""
    org, _, _ = world
    scope_add(store, schema, "kilbrae-ab", type_name="data_center", anchor=org,
              anchor_edges=["developer"], where=["country=CA"])
    candidate_add(store, schema, "kilbrae-ab", "Fir Yard", fields={"region": "TX"})
    assert "tdlr" in channels_from_pack(store, schema, "kilbrae-ab")["added"]
