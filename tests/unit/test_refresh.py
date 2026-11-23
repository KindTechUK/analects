"""Slice 26: a set's gaps become research tasks; what comes back is one batch of
proposals, and what found nothing is remembered (D49, D49d). Invented names (D29b)."""

from __future__ import annotations

from datetime import date

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.brief import build_brief, render_brief
from analects.core.checks import status_milestones
from analects.core.gaps import gap_report
from analects.core.refresh import (RefreshError, refresh_brief, refresh_record, render_refresh_brief,
                             support_brief)
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge
from analects.mcp.server import handle_read, handle_write

TODAY = date(2026, 9, 25)
TEXT = "Kilbrae Compute builds campuses in Texas. Old news from January."
PAGE = ("Kilbrae broke ground on the Alder campus on 2 September 2025. The Alder campus is "
        "planned at 1.2 GW. The Birch campus is going up quietly.")


def ev(store, schema, published="2026-09-01", quote="Kilbrae Compute builds campuses in Texas."):
    e, _, _ = add_event(store, schema.source_types, url=f"https://k.example/{published}",
                        source_type="press_release", locator="p.1", quote=quote, text=TEXT,
                        published_at=published)
    return e.id


@pytest.fixture
def org(store, schema):
    o = add_entity(store, schema, type_name="organisation",
                   fields={"name": "Kilbrae Compute", "type": "company"},
                   from_event=ev(store, schema), rejected_candidates="none").id
    merge(store, all_=True)
    return o


def site(store, schema, org, name, published="2026-09-01", **fields):
    known = [r["id"] for r in store.db.execute("SELECT id FROM entities WHERE type='data_center'")]
    s = add_entity(store, schema, type_name="data_center",
                   fields={"name": name, "country": "US", "region": "TX",
                           "county": "Loma County", **fields},
                   edges={"developer": org}, from_event=ev(store, schema, published),
                   rejected_candidates=",".join(known) or "none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return s


@pytest.fixture
def sites(store, schema, org):
    return {"alder": site(store, schema, org, "Alder Campus", status="construction"),
            "birch": site(store, schema, org, "Birch Campus", status="announced",
                          published="2026-01-10"),
            "fine": site(store, schema, org, "Fir Campus", status="operational")}


def brief(store, schema, ids, **kw):
    return refresh_brief(store, schema, ids=ids, on=TODAY, **kw)


# ------------------------------------------------------------------ the brief


def test_tasks_follow_the_gaps_one_per_entity_and_property(store, schema, sites):
    r = brief(store, schema, list(sites.values()))
    tasks = [(t["name"], t["property"]) for b in r["briefs"] for t in b["tasks"]]
    assert ("Alder Campus", "status") in tasks          # construction, undated
    assert ("Birch Campus", "status") in tasks          # announced, source stale
    assert not any(n == "Fir Campus" for n, _ in tasks)
    alder = next(t for b in r["briefs"] for t in b["tasks"] if t["name"] == "Alder Campus")
    assert {f["rule"] for f in alder["findings"]} == {"expect.status_dated"}
    assert "valid_from" in alder["ask"] and "reached this stage" in alder["ask"]
    assert alder["current"]["value"] == "construction" and not alder["current"]["dated"]


def test_thin_sourcing_is_taken_only_when_named(store, schema, org):
    e, _, _ = add_event(store, schema.source_types, url="https://tracker.example/x",
                        source_type="aggregator", locator="row 4", quote="Kilbrae Compute",
                        text=TEXT, published_at="2026-09-01")
    thin = add_entity(store, schema, type_name="data_center",
                      fields={"name": "Elm Site", "country": "US", "region": "TX",
                              "county": "Ward County", "status": "operational",
                              "it_power_mw": "40", "locality": "Monahans"},
                      edges={"developer": org}, from_event=e.id,
                      rejected_candidates="none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    r = brief(store, schema, [thin])
    rules = {f["rule"] for b in r["briefs"] for t in b["tasks"] for f in t["findings"]}
    assert "verify.thin_sourcing" not in rules
    r = brief(store, schema, [thin], rules=["verify.thin_sourcing"])
    assert r["tasks"] == 1
    task = r["briefs"][0]["tasks"][0]
    assert task["property"] == "*" and "independent source" in task["ask"]


def test_props_narrow_the_tasks(store, schema, sites):
    r = brief(store, schema, list(sites.values()), props=["county"])
    assert r["tasks"] == 0


def test_split_deals_disjoint_briefs_by_entity(store, schema, sites, org):
    more = [site(store, schema, org, f"Site {n}", status="construction") for n in range(4)]
    r = brief(store, schema, list(sites.values()) + more, split=2)
    assert len(r["briefs"]) == 2
    a, b = ({t["entity"] for t in br["tasks"]} for br in r["briefs"])
    assert a and b and not a & b
    assert r["briefs"][0]["refresh"]["part"] == "1 of 2"
    shape = r["briefs"][0]["results_shape"]
    assert [o["entity"] for o in shape["outcomes"]] == [t["entity"] for t in r["briefs"][0]["tasks"]]
    mention = shape["documents"][0]["mentions"][0]
    assert "edge" in mention and "OR" not in mention["property"]
    source_type = shape["documents"][0]["source_type"]
    assert "management_statement" in source_type and "…" not in source_type


def test_the_brief_reads_as_a_prompt(store, schema, sites):
    text = render_refresh_brief(brief(store, schema, list(sites.values()))["briefs"][0])
    assert "TASKS (" in text and "we hold: construction since" in text
    assert "RETURN exactly this JSON" in text and "nothing_newer" in text


def test_a_target_is_required(store, schema):
    with pytest.raises(RefreshError, match="say which entities"):
        refresh_brief(store, schema)


# ----------------------------------------------------------------- record


def results(sites, tmp_path, **extra):
    f = tmp_path / "page.txt"
    f.write_text(PAGE)
    return {"researcher": "scout", "refresh": {"target": {"ids": list(sites.values())}},
            "outcomes": [
                {"entity": sites["alder"], "property": "status", "outcome": "updated",
                 "note": "the groundbreaking release"},
                {"entity": sites["birch"], "property": "status", "outcome": "nothing_newer",
                 "note": "no news since January"}],
            "documents": [{"url": "https://kilbrae.example/alder", "source_type": "press_release",
                           "published_at": "2025-09-03", "text_file": str(f),
                           "mentions": [
                               {"entity_text": "Alder Campus", "type": "data_center",
                                "property": "status", "value": "construction",
                                "valid_from": "2025-09-02", "locator": "para. 1",
                                "quote": "Kilbrae broke ground on the Alder campus on 2 September 2025."},
                               {"entity_text": "Alder Campus", "type": "data_center",
                                "property": "it_power_mw", "value": "1.2 GW",
                                "locator": "para. 2",
                                "quote": "The Alder campus is planned at 1.2 GW."}]}],
            **extra}


def test_record_stages_one_changeset_and_logs_outcomes(store, schema, sites, tmp_path):
    r = refresh_record(store, schema, results(sites, tmp_path))
    assert r["outcomes"] == {"updated": 1, "nothing_newer": 1}
    assert r["staged"] == 2 and r["support"] == {"supported": 2}
    cs = store.get("changesets", r["changeset"])
    assert cs.agent == "scout" and cs.label.startswith("refresh")
    rows = store.query("SELECT * FROM attempts ORDER BY created_at, id")
    assert sorted((a.entity_id, a.outcome) for a in rows) == sorted(
        [(sites["alder"], "updated"), (sites["birch"], "nothing_newer")])
    assert all(a.changeset_id == r["changeset"] for a in rows)
    assert store.query("SELECT * FROM refreshes")[0].changeset_id == r["changeset"]


def test_a_bad_document_takes_nothing_else_down(store, schema, sites, tmp_path):
    res = results(sites, tmp_path)
    res["documents"].append({"url": "https://x.example", "source_type": "reporting",
                             "mentions": []})
    r = refresh_record(store, schema, res)
    assert r["staged"] == 2 and "error" in r["documents"][1]


def test_an_outcome_must_be_one_we_know(store, schema, sites, tmp_path):
    res = results(sites, tmp_path)
    res["outcomes"][0]["outcome"] = "done"
    with pytest.raises(RefreshError, match="nothing_newer"):
        refresh_record(store, schema, res)


def test_updated_with_nothing_staged_is_warned(store, schema, sites, tmp_path):
    res = results(sites, tmp_path, documents=[])
    r = refresh_record(store, schema, res)
    assert any("reported updated" in w for w in r["warnings"])
    assert store.get("changesets", r["changeset"]).status == "closed"


# ------------------------------------------------------- nothing newer, remembered


def test_nothing_newer_is_marked_and_held_back_until_retry(store, schema, sites, tmp_path,
                                                           monkeypatch):
    refresh_record(store, schema, results(sites, tmp_path, documents=[]))
    rep = gap_report(store, schema, [sites["birch"]], on=TODAY)
    status = next(i for i in rep["entities"][0]["issues"] if i["property"] == "status")
    assert status["searched"]["outcome"] == "nothing_newer"
    assert status["searched"]["by"] == "tester/scout"
    r = brief(store, schema, [sites["birch"]], props=["status"])
    assert r["tasks"] == 0 and r["held_back"][0]["property"] == "status"
    assert brief(store, schema, [sites["birch"]], props=["status"], retry=True)["tasks"] == 1


def test_a_searched_finding_sorts_below_the_rest(store, schema, sites, tmp_path):
    refresh_record(store, schema, results(sites, tmp_path, documents=[]))
    rep = gap_report(store, schema, [sites["alder"], sites["birch"]], on=TODAY,
                     props=["status"])
    birch = next(e for e in rep["entities"] if e["id"] == sites["birch"])
    assert rep["entities"][-1]["id"] == sites["birch"]
    assert any(i["searched"] for i in birch["issues"])


def test_a_new_merged_claim_ends_the_searched_mark(store, schema, sites, tmp_path):
    refresh_record(store, schema, results(sites, tmp_path, documents=[]))
    e = ev(store, schema, published="2026-09-20")
    add_claim(store, schema, entity_id=sites["birch"], prop="status", raw="announced",
              from_event=e)
    merge(store, all_=True, schema=schema)
    rep = gap_report(store, schema, [sites["birch"]], on=TODAY)
    assert not any(i["searched"] for e_ in rep["entities"] for i in e_["issues"])


# ------------------------------------------------------------------- support


def test_support_brief_lists_only_what_the_rules_could_not_read(store, schema, sites, tmp_path):
    res = results(sites, tmp_path)
    res["documents"][0]["mentions"][0].pop("valid_from")       # a status with no date
    r = refresh_record(store, schema, res)
    b = support_brief(store, schema, changeset=r["changeset"])
    assert [i["property"] for i in b["items"]] == ["status"]
    assert "broke ground" in b["items"][0]["context"]
    assert b["results_shape"]["judgements"][0]["target"] == b["items"][0]["target"]


# ---------------------------------------------------------------- milestones


def test_milestones_are_dated_by_when_they_happened(store, schema, sites, tmp_path):
    r = refresh_record(store, schema, results(sites, tmp_path))
    merge(store, changeset_id=r["changeset"], schema=schema)
    e = ev(store, schema, published="2026-09-02")
    add_claim(store, schema, entity_id=sites["alder"], prop="status", raw="operational",
              from_event=e, kind="projection", valid_from="2027-06")
    merge(store, all_=True, schema=schema)
    ms = status_milestones(store, schema.entity("data_center"), sites["alder"])
    assert [(m["status"], m["date"], m["expected"]) for m in ms] == [
        ("construction", "2025-09-02", False), ("operational", "2027-06", True)]
    text = render_brief(build_brief(store, schema, sites["alder"], on=TODAY), schema)
    assert "milestones: construction 2025-09-02 · operational expected 2027-06" in text


def test_a_status_with_no_date_is_a_gap_until_it_has_one(store, schema, sites, tmp_path):
    before = gap_report(store, schema, [sites["alder"]], on=TODAY,
                        rules=["expect.status_dated"])
    assert before["rules"][0]["count"] == 1
    r = refresh_record(store, schema, results(sites, tmp_path))
    merge(store, changeset_id=r["changeset"], schema=schema)
    after = gap_report(store, schema, [sites["alder"]], on=TODAY, rules=["expect.status_dated"])
    assert after["rules"] == []


# -------------------------------------------------------------- CLI and MCP


def test_cli_and_mcp_agree(store, schema, sites, tmp_path):
    ids = ",".join(sites.values())
    out = CliRunner().invoke(app, ["refresh", "brief", "--ids", ids, "--split", "2",
                                   "--out", str(tmp_path / "briefs")])
    assert out.exit_code == 0, out.output
    assert "task(s)" in out.output and (tmp_path / "briefs").exists()
    via_mcp = handle_read("refresh_brief", ids=list(sites.values()))
    assert via_mcp["tasks"] == brief(store, schema, list(sites.values()))["tasks"]
    f = tmp_path / "r.json"
    import json
    f.write_text(json.dumps(results(sites, tmp_path)))
    out = CliRunner().invoke(app, ["refresh", "record", "--results", str(f)])
    assert out.exit_code == 0, out.output
    assert "staged 2 claim(s): 2 supported" in out.output
    rec = handle_write("refresh_record", results=results(sites, tmp_path, documents=[]))
    assert rec["ok"] and rec["outcomes"] == {"updated": 1, "nothing_newer": 1}
