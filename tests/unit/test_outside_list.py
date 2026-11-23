"""Slice 34: how much of an outside list the scope holds (D59).

The public site showed 23 Scottish data centres; a newsroom's map showed 39.
The difference was not the engine but where we had looked, and nothing
counted it. An outside list is a channel whose names become candidates; once
each has a disposition, the share of the list we hold is a count. Invented
names throughout (D29b).
"""

from __future__ import annotations

from analects.core.config import load_config
from analects.core.research import render_research_prompt, research_prompt
from analects.core.scopes import (candidate_list, candidate_resolve, list_recall,
                            render_sweep_plan, sweep_plan, sweep_record)
from analects.mcp.server import handle_read

from .test_scopes import kilbrae, world  # noqa: F401  (the fixture and its scope)

LIST = "newsroom-map"


def record_list(store, schema, sites, *, local_only: bool = False):
    """A newsroom's map of six names, recorded as candidates on a channel of
    its own, with the members the recorder recognised."""
    return sweep_record(store, schema, "kilbrae-sites", {
        "new_channels": [{"name": LIST, "kind": "list", "local_only": local_only,
                          "how": "the Gazette's map of Kilbrae sites (invented)"}],
        "checked": [{"channel": LIST, "note": "every point on the map, names only"}],
        "candidates": [
            {"name": "Alder Campus", "channel": LIST},
            {"name": "Birch Campus (North)", "channel": LIST, "member": "Birch Campus",
             "note": "a phase of the Birch campus, as the map splits it"},
            {"name": "Fir Energy Park", "channel": LIST, "fields": {"country": "CA"}},
            {"name": "Alder Campus II", "channel": LIST},
            {"name": "Gum Tree Hub", "channel": LIST},
            {"name": "Hazel Point", "channel": LIST}]}, cfg=load_config())


def settle(store, schema, sites):
    by = {c["name"]: c["id"] for c in candidate_list(store, "kilbrae-sites")}
    candidate_resolve(store, schema, by["Alder Campus II"], "duplicate",
                      entity=sites["Alder"], why="the map shows Alder twice")
    candidate_resolve(store, schema, by["Gum Tree Hub"], "unsourced",
                      why="no page names it but the map")


def test_the_share_of_a_list_we_hold_is_counted(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US"])
    record_list(store, schema, sites)
    settle(store, schema, sites)
    (row,) = list_recall(store, "kilbrae-sites")
    assert row["channel"] == LIST and row["names"] == 6
    assert (row["matched"], row["excluded"], row["duplicate"], row["unsourced"],
            row["open"]) == (2, 1, 1, 1, 1)
    # out of scope: the excluded and the duplicate; held: the two matched
    assert (row["in_scope"], row["held"], row["recall"]) == (4, 2, 0.5)


def test_a_phase_on_the_list_is_matched_to_its_campus(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    birch = next(c for c in candidate_list(store, "kilbrae-sites")
                 if c["name"] == "Birch Campus (North)")
    assert (birch["disposition"], birch["entity_id"]) == ("matched", sites["Birch"])


def test_the_plan_and_the_prompt_say_how_much_of_the_list_is_held(store, schema,
                                                                  world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US"])
    record_list(store, schema, sites)
    settle(store, schema, sites)
    plan = render_sweep_plan(sweep_plan(store, schema, "kilbrae-sites"))
    assert ("newsroom-map: 6 name(s) — 2 matched, 1 excluded, 1 duplicate, 1 unsourced, "
            "1 open (2 of 4 in scope held: 50%)") in plan
    prompt = render_research_prompt(research_prompt(store, schema, "kilbrae-sites"))
    assert "Against the list newsroom-map: 6 name(s)" in prompt
    assert "Hazel Point" in prompt                  # still open: the next run looks


def test_a_list_kept_local_is_counted_but_never_in_a_prompt(store, schema,
                                                            world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites, local_only=True)
    assert list_recall(store, "kilbrae-sites")[0]["names"] == 6
    prompt = render_research_prompt(research_prompt(store, schema, "kilbrae-sites"))
    assert "newsroom-map" not in prompt and "Hazel Point" not in prompt


def test_every_surface_gives_the_same_count(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org, exclusions=["country!=US"])
    record_list(store, schema, sites)
    out = handle_read("sweep_plan", set="kilbrae-sites")
    assert out["ok"] and out["recall"][0]["names"] == 6


def test_a_site_found_on_an_operators_page_is_placed_by_its_postcode(store, schema,
                                                                     world):  # noqa: F811
    # an operator's page gives an address, never "Scotland": the postcode area
    # says which nation it is in, and the site then belongs to a scope on it
    from analects.core.scopes import scope_add, scope_members
    scope_add(store, schema, "scottish-sites", type_name="data_center",
              where=["region=Scotland"], criteria="data centres in Scotland (invented)")
    page = ("Our invented Glen data centre is at 1 Example Road, Glasgow G41 1EE. "
            "It has hosted customers since 2001.")
    out = sweep_record(store, schema, "scottish-sites", {"documents": [{
        "url": "https://operator.example/glen", "source_type": "management_statement",
        "text": page, "mentions": [
            {"entity_text": "Glen data centre", "type": "data_center", "property": "address",
             "value": "1 Example Road, Glasgow G41 1EE",
             "quote": "at 1 Example Road, Glasgow G41 1EE", "locator": "p1"}]}]},
        cfg=load_config())
    placed = [p for p in out.get("located", []) if p.get("property") == "region"]
    assert placed and placed[0]["method"] == "postcode_in_scotland"
    from analects.core.writes import merge
    merge(store, changeset_id=out["changeset"], schema=schema, policy="auto")
    assert len(scope_members(store, schema, "scottish-sites")[0]) == 1
    assert schema.place_of_postcode("Berwick-upon-Tweed TD15 1AB") == "England"


# ------------------------------------------- a later report settles a candidate


def by_name(store, name):
    return next(c for c in candidate_list(store, "kilbrae-sites") if c["name"] == name)


def test_a_later_report_matches_an_open_candidate_to_a_member(store, schema,
                                                             world):  # noqa: F811
    """Researchers came back saying which member an open name was; the name stayed
    open, because a name seen before was returned untouched (12 Nov 2026)."""
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    assert by_name(store, "Hazel Point")["disposition"] == "open"
    sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": LIST}],
        "candidates": [{"name": "Hazel Point", "channel": LIST, "member": "Birch Campus"}]},
        cfg=load_config())
    hazel = by_name(store, "Hazel Point")
    assert (hazel["disposition"], hazel["entity_id"]) == ("matched", sites["Birch"])


def test_a_later_report_adds_an_open_candidate_as_the_site_it_documented(
        store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    page = "Gum Tree Hub, a new data centre in Loma County, will reach 60 MW."
    out = sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": LIST}],
        "candidates": [{"name": "Gum Tree Hub", "channel": LIST,
                        "added_as": "Gum Tree Hub data centre"}],
        "documents": [{"url": "https://press.example/gum", "source_type": "reporting",
                       "text": page, "mentions": [
                           {"entity_text": "Gum Tree Hub data centre", "type": "data_center",
                            "property": "it_power_mw", "value": "60",
                            "quote": "will reach 60 MW", "locator": "p1"}]}]},
        cfg=load_config())
    gum = by_name(store, "Gum Tree Hub")
    created = [r.id for r in store.query(
        "SELECT id FROM entities WHERE changeset_id=?", (out["changeset"],))]
    assert gum["disposition"] == "added" and gum["entity_id"] in created


def test_a_decided_candidate_is_not_redecided_by_a_later_report(store, schema,
                                                                world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    settle(store, schema, sites)                    # Gum Tree Hub: unsourced
    sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": LIST}],
        "candidates": [{"name": "Gum Tree Hub", "channel": LIST, "member": "Birch Campus"}]},
        cfg=load_config())
    assert by_name(store, "Gum Tree Hub")["disposition"] == "unsourced"


def test_added_as_names_a_site_not_an_organisation_of_the_same_name(
        store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    page = "Gum Tree Hub, a data centre Gum Tree Hub is developing, will reach 60 MW."
    out = sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": LIST}],
        "candidates": [{"name": "Gum Tree Hub", "channel": LIST, "added_as": "Gum Tree Hub"}],
        "documents": [{"url": "https://press.example/gum", "source_type": "reporting",
                       "text": page, "mentions": [
                           {"entity_text": "Gum Tree Hub", "type": "data_center",
                            "property": "it_power_mw", "value": "60",
                            "quote": "will reach 60 MW", "locator": "p1"},
                           {"entity_text": "Gum Tree Hub", "type": "data_center",
                            "edge": "developer", "value": "Gum Tree Hub",
                            "quote": "a data centre Gum Tree Hub is developing",
                            "locator": "p1"}]}]},
        cfg=load_config())
    site = [r.id for r in store.query(
        "SELECT id FROM entities WHERE changeset_id=? AND type='data_center'",
        (out["changeset"],))]
    gum = by_name(store, "Gum Tree Hub")
    assert gum["disposition"] == "added" and [gum["entity_id"]] == site


def test_added_as_reads_the_name_a_type_is_known_by(store, schema, world):  # noqa: F811
    """A permit is known by its title, not a name."""
    from analects.core.scopes import scope_add
    scope_add(store, schema, "loma-permits", type_name="permit",
              where=["authority=Loma County"], criteria="permits Loma County issued (invented)")
    page = "Loma County issued the Gum Tree building permit on 3 March."
    sweep_record(store, schema, "loma-permits", {
        "new_channels": [{"name": "county-list", "kind": "list", "how": "invented"}],
        "checked": [{"channel": "county-list"}],
        "candidates": [{"name": "Permit 26-1", "channel": "county-list",
                        "added_as": "Gum Tree building permit"}],
        "documents": [{"url": "https://loma.example/p", "source_type": "official_record",
                       "text": page, "mentions": [
                           {"entity_text": "Gum Tree building permit", "type": "permit",
                            "property": "authority", "value": "Loma County",
                            "quote": "Loma County issued", "locator": "p1"}]}]},
        cfg=load_config())
    (permit,) = [c for c in candidate_list(store, "loma-permits")]
    assert permit["disposition"] == "added"


def test_one_report_cannot_decide_a_candidate_twice(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    record_list(store, schema, sites)
    page = "Hazel Point data centre will reach 60 MW."
    sweep_record(store, schema, "kilbrae-sites", {
        "checked": [{"channel": LIST}],
        "candidates": [
            {"name": "Hazel Point", "channel": LIST, "added_as": "Hazel Point data centre"},
            {"name": "Hazel Point", "channel": LIST, "member": "Birch Campus"}],
        "documents": [{"url": "https://press.example/hazel", "source_type": "reporting",
                       "text": page, "mentions": [
                           {"entity_text": "Hazel Point data centre", "type": "data_center",
                            "property": "it_power_mw", "value": "60",
                            "quote": "will reach 60 MW", "locator": "p1"}]}]},
        cfg=load_config())
    hazel = by_name(store, "Hazel Point")
    assert (hazel["disposition"], hazel["entity_id"]) == ("matched", sites["Birch"])
