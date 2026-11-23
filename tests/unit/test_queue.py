"""Slice 26: the review queue — one item per proposal, decided one key at a time
or by filter (D49c). Invented names (D29b)."""

from __future__ import annotations

import json
import re

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.queue import (QueueError, apply_decisions, build_queue, render_html, render_queue,
                           run_keys)
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge
from analects.mcp.server import handle_review

TEXT = ("Kilbrae broke ground on the Alder campus on 2 September 2025. The Alder campus is "
        "planned at 1.2 GW. The Alder campus will draw 1,500 MW. Alder reached a milestone.")
LOCAL = "The Alder campus sits in Loma County."


@pytest.fixture
def alder(store, schema):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/a",
                        source_type="press_release", locator="p.1",
                        quote="The Alder campus is planned at 1.2 GW.", text=TEXT,
                        published_at="2026-09-01")
    s = add_entity(store, schema, type_name="data_center",
                   fields={"name": "Alder Campus", "country": "US", "region": "TX",
                           "status": "permitted", "it_power_mw": "1000"},
                   from_event=e.id, rejected_candidates="none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return s


def propose(store, schema, entity, prop, value, quote, *, url="https://k.example/news",
            text=TEXT, **kw):
    e, _, _ = add_event(store, schema.source_types, url=url, source_type="press_release",
                        locator="p.2", quote=quote, text=text, published_at="2026-09-20")
    return add_claim(store, schema, entity_id=entity, prop=prop, raw=value, from_event=e.id,
                     **kw).id


@pytest.fixture
def proposals(store, schema, alder):
    return {
        "status": propose(store, schema, alder, "status", "construction",
                          "Kilbrae broke ground on the Alder campus on 2 September 2025.",
                          valid_from="2025-09-02"),
        "power": propose(store, schema, alder, "it_power_mw", "1200",
                         "The Alder campus is planned at 1.2 GW."),
        "wrong": propose(store, schema, alder, "it_power_mw", "1200",
                         "The Alder campus will draw 1,500 MW."),
        "county": propose(store, schema, alder, "county", "Loma County",
                          "The Alder campus sits in Loma County.",
                          url="https://local.example/alder", text=LOCAL),
    }


def test_an_item_shows_what_we_hold_what_is_proposed_and_why(store, schema, proposals):
    q = build_queue(store, schema)
    by_id = {i["id"]: i for i in q["items"]}
    s = by_id[proposals["status"]]
    assert s["old"]["value"] == "permitted" and s["new"]["value"] == "construction"
    assert s["new"]["valid_from"] == "2025-09-02" and s["change"] == "changed"
    assert s["quote"].startswith("Kilbrae broke ground") and s["source"]["domain"] == "k.example"
    assert s["support"]["verdict"] == "supported"
    assert by_id[proposals["county"]]["change"] == "missing"
    assert by_id[proposals["wrong"]]["support"]["verdict"] == "not_supported"


def test_filters_narrow_and_group_by_source(store, schema, proposals):
    q = build_queue(store, schema, support=["supported"])
    assert {i["id"] for i in q["items"]} == {proposals["status"], proposals["power"],
                                             proposals["county"]}
    assert [i["source"]["domain"] for i in q["items"]] == ["k.example", "k.example",
                                                           "local.example"]
    assert [i["id"] for i in build_queue(store, schema, props=["county"])["items"]] == \
        [proposals["county"]]
    assert [i["id"] for i in build_queue(store, schema, source="local")["items"]] == \
        [proposals["county"]]
    assert {i["id"] for i in build_queue(store, schema, change=["missing"])["items"]} == \
        {proposals["county"]}
    text = render_queue(build_queue(store, schema))
    assert "https://local.example/alder" in text and "permitted → construction" in text


def test_new_entities_are_decided_in_review_not_here(store, schema, proposals):
    e, _, _ = add_event(store, schema.source_types, url="https://k.example/new",
                        source_type="press_release", locator="p.1",
                        quote="The Alder campus is planned at 1.2 GW.", text=TEXT)
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Birch Campus", "country": "US"}, from_event=e.id,
               rejected_candidates="none")
    q = build_queue(store, schema)
    assert q["new_entities"] == 1 and len(q["items"]) == 4


def test_accept_reject_edit_and_skip(store, schema, proposals):
    out = apply_decisions(store, schema, [
        {"id": proposals["status"], "action": "accept"},
        {"id": proposals["wrong"], "action": "reject", "why": "the release says 1,500 MW"},
        {"id": proposals["power"], "action": "edit", "value": "1.2 GW", "valid_from": "2026-09"},
        {"id": proposals["county"], "action": "skip"}], actor="user", surface="cli")
    assert (out["accepted"], out["rejected"], out["edited"], out["skipped"]) == (1, 1, 1, 1)
    assert store.get("claims", proposals["status"]).status == "merged"
    assert store.get("claims", proposals["wrong"]).status == "rejected"
    assert store.get("claims", proposals["power"]).status == "rejected"
    edited = store.get("claims", out["results"][2]["into"])
    assert edited.status == "merged" and edited.valid_from == "2026-09"
    assert edited.event_id == store.get("claims", proposals["power"]).event_id
    assert store.get("claims", proposals["county"]).status == "staged"
    why = store.query("SELECT why FROM reviews WHERE target_id=?", (proposals["power"],))
    assert why[0].why.startswith("edited: 1,200 MW → 1.2 GW from 2026-09")


def test_every_decision_is_checked_before_any_lands(store, schema, proposals):
    with pytest.raises(QueueError, match="action is one of"):
        apply_decisions(store, schema, [{"id": proposals["status"], "action": "accept"},
                                        {"id": proposals["power"], "action": "maybe"}])
    assert store.get("claims", proposals["status"]).status == "staged"
    with pytest.raises(QueueError, match="new value or valid_from"):
        apply_decisions(store, schema, [{"id": proposals["power"], "action": "edit"}])


def test_keys_decide_undo_and_stop(store, schema, proposals):
    items = build_queue(store, schema)["items"]
    keys = iter(["a", "r", "u", "s", "x", "e", "q"])
    answers = iter(["1.2 GW", "2026-09"])
    seen = []
    decisions = run_keys(items, getchar=lambda: next(keys), echo=seen.append,
                         prompt=lambda text, default: next(answers) if "value" in text or
                         "valid" in text else "")
    assert [d["action"] for d in decisions] == ["accept", "skip", "edit"]
    assert decisions[2]["value"] == "1.2 GW" and decisions[2]["valid_from"] == "2026-09"
    assert any("undone" in line for line in seen)
    assert any("not a key" in line for line in seen)


def test_the_cli_loop_applies_only_after_yes(store, schema, proposals):
    runner = CliRunner()
    out = runner.invoke(app, ["review", "--queue", "-i", "--support", "supported"],
                        input="a\na\ns\nn\n")
    assert out.exit_code == 0, out.output
    assert "2 accept, 1 skip" in out.output and "nothing applied" in out.output
    assert store.get("claims", proposals["status"]).status == "staged"
    out = runner.invoke(app, ["review", "--queue", "-i", "--support", "supported"],
                        input="a\na\nq\ny\n")
    assert "applied: 2 accepted" in out.output, out.output


def test_bulk_needs_yes(store, schema, proposals):
    runner = CliRunner()
    out = runner.invoke(app, ["review", "--queue", "--support", "supported", "--accept"])
    assert out.exit_code == 0 and "would accept 3 proposal(s); add --yes" in out.output
    assert store.get("claims", proposals["status"]).status == "staged"
    out = runner.invoke(app, ["review", "--queue", "--support", "not_supported", "--reject",
                              "--why", "the quote says otherwise", "--yes"])
    assert "applied: 1 rejected" in out.output, out.output
    assert store.get("claims", proposals["wrong"]).status == "rejected"


def test_the_page_is_self_contained_and_its_decisions_apply(store, schema, proposals, tmp_path):
    html = render_html(build_queue(store, schema))
    assert proposals["status"] in html
    assert not re.search(r"""(src|href)=["']https?://""", html)
    assert "fetch(" not in html and "XMLHttpRequest" not in html
    page = tmp_path / "queue.html"
    out = CliRunner().invoke(app, ["review", "--queue", "--html", str(page)])
    assert out.exit_code == 0 and page.exists()
    decisions = tmp_path / "decisions.json"
    decisions.write_text(json.dumps({"decisions": [
        {"id": proposals["status"], "action": "accept"},
        {"id": proposals["wrong"], "action": "reject", "why": "says 1,500"}]}))
    out = CliRunner().invoke(app, ["review", "--apply", str(decisions)])
    assert "applied: 1 accepted, 1 rejected" in out.output, out.output


def test_mcp_lists_and_decides(store, schema, proposals):
    r = handle_review("queue", support=["supported"])
    assert r["ok"] and len(r["items"]) == 3
    r = handle_review("decide", action="accept", support=["supported"], source="local",
                      by="user", why="user: accept the local paper")
    assert r["ok"] and r["accepted"] == 1
    r = handle_review("decide", decisions=[{"id": proposals["wrong"], "action": "reject"}],
                      by="user")
    assert r["ok"] and r["rejected"] == 1
    assert handle_review("decide", support=["supported"])["ok"] is False


# ------------------------------------------------- the page a person decides from (D49f)


def _page_data(page: str) -> dict:
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_an_item_carries_the_capture_around_its_quote(store, schema, proposals):
    by_id = {i["id"]: i for i in build_queue(store, schema)["items"]}
    ctx = by_id[proposals["power"]]["context"]
    assert ctx["text"][ctx["start"]:ctx["end"]] == "The Alder campus is planned at 1.2 GW."
    assert "Kilbrae broke ground" in ctx["text"] and "Alder reached a milestone." in ctx["text"]
    assert not ctx["more_before"] and not ctx["more_after"]


def test_the_context_is_capped_and_says_the_capture_goes_on(store, schema, alder):
    from analects.core.sources import CONTEXT_MAX
    quote = "The Alder campus will be served by the Fenwick substation."
    text = ("Filler about the county budget. " * 120) + quote + (" Unrelated minutes. " * 200)
    cid = propose(store, schema, alder, "county", "Loma County", quote,
                  url="https://minutes.example/long", text=text)
    item = next(i for i in build_queue(store, schema)["items"] if i["id"] == cid)
    ctx = item["context"]
    assert len(ctx["text"]) <= CONTEXT_MAX and len(ctx["text"]) < len(text)
    assert ctx["text"][ctx["start"]:ctx["end"]] == quote
    assert ctx["more_before"] and ctx["more_after"]


def test_a_withheld_capture_is_not_shown(store, schema, alder):
    text = LOCAL + " The Gorsemoor council meets on Tuesdays."
    cid = propose(store, schema, alder, "county", "Loma County", LOCAL,
                  url="https://local.example/withheld", text=text)
    ev = store.get("events", store.get("claims", cid).event_id)
    store.db.execute("UPDATE captures SET withheld=1 WHERE source_id=?", (ev.source_id,))
    store.commit()
    q = build_queue(store, schema)
    item = next(i for i in q["items"] if i["id"] == cid)
    assert item["context"] is None and item["quote"] == LOCAL
    assert "meets on Tuesdays" not in render_html(q)


def test_the_page_shows_the_checkers_reason_and_each_entitys_summary(store, schema, proposals):
    from analects.core.refresh import support_record
    support_record(store, schema, {"researcher": "minicheck", "judgements": [
        {"target": proposals["wrong"], "verdict": "not_supported",
         "why": "the release says 1,500 MW, not 1.2 GW"}]})
    page = render_html(build_queue(store, schema))
    data = _page_data(page)
    wrong = next(i for i in data["items"] if i["id"] == proposals["wrong"])
    assert wrong["support"]["checker"]["why"] == "the release says 1,500 MW, not 1.2 GW"
    assert "checker.why" in page                      # the page renders it, beside the rule's
    held = {h["property"]: h for h in data["entities"][wrong["entity"]]["held"]}
    assert held["status"]["value"] == "permitted" and held["status"]["since"]
    assert held["it_power_mw"]["value"] == "1,000 MW"


def test_the_page_stays_self_contained_and_writes_no_markup_from_data(store, schema,
                                                                      proposals):
    page = render_html(build_queue(store, schema))
    assert not re.search(r"""(src|href)=["']https?://""", page)
    assert not re.search(r"<link\b|@import|url\(", page)
    assert "fetch(" not in page and "XMLHttpRequest" not in page
    assert "innerHTML" not in page and "outerHTML" not in page
    assert "insertAdjacentHTML" not in page and "document.write" not in page
    assert "window.prompt" not in page and "window.alert" not in page
    assert 'rel = \'noopener noreferrer\'' in page and "target = '_blank'" in page
    for key in "jkaresut":
        assert f"k === '{key}'" in page


def test_a_closing_tag_in_the_data_cannot_end_the_script(store, schema, alder):
    quote = "The Alder campus notice reads </script><b>x</b> in full."
    cid = propose(store, schema, alder, "county", "Loma County", quote,
                  url="https://k.example/odd", text="Preamble. " + quote + " After.")
    page = render_html(build_queue(store, schema))
    assert "</script><b>" not in page
    assert any(i["id"] == cid and i["quote"] == quote for i in _page_data(page)["items"])


def test_advice_attaches_to_its_item_by_id(store, schema, proposals):
    advice = {"decisions": [
        {"id": proposals["wrong"], "action": "reject", "why": "the quote says 1,500 MW",
         "confidence": 0.9},
        {"id": proposals["power"], "action": "edit", "value": "1.2 GW", "confidence": 0.6}]}
    q = build_queue(store, schema, advice=advice)
    by_id = {i["id"]: i for i in q["items"]}
    assert by_id[proposals["wrong"]]["advice"] == {"action": "reject",
                                                   "why": "the quote says 1,500 MW",
                                                   "confidence": 0.9}
    assert by_id[proposals["power"]]["advice"]["value"] == "1.2 GW"
    assert "advice" not in by_id[proposals["status"]]
    text = render_queue(q)
    assert "advice: reject (0.9) — the quote says 1,500 MW" in text
    assert "advice: edit → 1.2 GW (0.6)" in text


def test_advice_for_an_item_not_in_the_queue_or_with_a_bad_action_is_refused(
        store, schema, proposals):
    with pytest.raises(QueueError, match="cl_nothere"):
        build_queue(store, schema, advice={"decisions": [{"id": "cl_nothere",
                                                          "action": "accept"}]})
    with pytest.raises(QueueError, match="not 'approve'"):
        build_queue(store, schema, advice={"decisions": [{"id": proposals["status"],
                                                          "action": "approve"}]})
    with pytest.raises(QueueError, match="new value or valid_from"):
        build_queue(store, schema, advice=[{"id": proposals["power"], "action": "edit"}])
    # filtered out is not in this queue
    with pytest.raises(QueueError, match=proposals["county"]):
        build_queue(store, schema, props=["status"],
                    advice=[{"id": proposals["county"], "action": "accept"}])


def test_the_cli_writes_advice_onto_the_page_and_its_decisions_still_apply(
        store, schema, proposals, tmp_path):
    advice = tmp_path / "advice.json"
    advice.write_text(json.dumps({"decisions": [
        {"id": proposals["wrong"], "action": "reject", "why": "the quote says 1,500 MW",
         "confidence": 0.8}]}))
    page = tmp_path / "queue.html"
    out = CliRunner().invoke(app, ["review", "--queue", "--html", str(page),
                                   "--advice", str(advice)])
    assert out.exit_code == 0, out.output
    data = _page_data(page.read_text())
    wrong = next(i for i in data["items"] if i["id"] == proposals["wrong"])
    assert wrong["advice"]["why"] == "the quote says 1,500 MW"
    out = CliRunner().invoke(app, ["review", "--queue", "--advice", str(advice)])
    assert "advice: reject (0.8)" in out.output, out.output
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"decisions": [{"id": "cl_gone", "action": "accept"}]}))
    out = CliRunner().invoke(app, ["review", "--queue", "--html", str(page),
                                   "--advice", str(bad)])
    assert out.exit_code != 0 and "cl_gone" in out.output
    # advice taken on the page is an ordinary decision: what the page saves is the
    # advice without its confidence, and it applies as any decisions file does
    taken = tmp_path / "decisions.json"
    taken.write_text(json.dumps({"decisions": [
        {"id": proposals["wrong"], "action": "reject", "why": "the quote says 1,500 MW"}]}))
    out = CliRunner().invoke(app, ["review", "--apply", str(taken)])
    assert "applied: 1 rejected" in out.output, out.output


def test_mcp_queue_takes_advice(store, schema, proposals):
    r = handle_review("queue", advice={"decisions": [{"id": proposals["status"],
                                                      "action": "accept"}]})
    assert r["ok"] and next(i for i in r["items"]
                            if i["id"] == proposals["status"])["advice"]["action"] == "accept"
    r = handle_review("queue", advice=[{"id": "cl_gone", "action": "accept"}])
    assert r["ok"] is False and "cl_gone" in r["error"]
