"""Slice 31: nothing in a report is lost between the report and the graph (D56).

Run 1 of the real Crusoe sweep was recorded by hand: the recorder read the
report, fetched each page, grepped for each quote and wrote the results. One of
the report's quotes was not on the page it cited, and nothing would have said
so; any fact the recorder left out was simply not recorded. The engine now does
that bookkeeping: every cited page read once, every quote checked against it,
and every cited URL accounted for when the results are recorded.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core import fetch as fetching
from analects.core.config import load_config
from analects.core.report import (ReportError, account, prepare_report, render_prepared,
                            report_quotes, report_urls)
from analects.core.research import render_research_prompt, research_prompt
from analects.core.scopes import channels_from_pack, sweep_record
from analects.core.writes import WriteError
from analects.mcp.server import handle_check
from tests.unit.test_scopes import event, kilbrae, world          # noqa: F401

PAGES = {
    "https://county.example/alder": "<p>Crews began site work on the Alder Campus on 20 July "
                                    "2026, the county engineer said.</p>",
    "https://gazette.example/birch": "<p>The Birch Campus was approved by the Ash County board "
                                     "on Tuesday, by four votes to one.</p>",
}

REPORT = """# Kilbrae sites

- Alder: site work began (county engineer, https://county.example/alder):
  "Crews began site work on the Alder Campus on 20 July 2026".
- Birch: the Gazette says "construction of the Birch Campus started in August"
  ([Gazette](https://gazette.example/birch)).
- Cedar: the Courier reports a delay, https://courier.example/cedar.

## WHERE I LOOKED
- https://tracker.example/kilbrae — pointers only.
- https://county.example/alder, again.
"""


@pytest.fixture
def pages(monkeypatch, tmp_path):
    def read(url, t, m):
        if url not in PAGES:
            raise fetching.FetchError(f"{url} returned 403. Many sources refuse automated "
                                      "requests")
        return PAGES[url]
    monkeypatch.setattr(fetching, "READER", read)
    (tmp_path / "analects.yaml").write_text("fetch: record\n")


def scope(store, schema, org):
    kilbrae(store, schema, org)
    channels_from_pack(store, schema, "kilbrae-sites")
    return "kilbrae-sites"


# ------------------------------------------------------------------ reading


def test_every_cited_url_once_with_its_line():
    cited = report_urls(REPORT)
    assert [c.url for c in cited] == [
        "https://county.example/alder", "https://gazette.example/birch",
        "https://courier.example/cedar", "https://tracker.example/kilbrae"]
    assert cited[2].line.startswith("Cedar: the Courier reports a delay")


def test_a_url_loses_the_punctuation_around_it():
    text = ("See (https://a.example/x). Also https://b.example/y, and "
            "https://en.example/wiki/Foo_(bar) and <https://c.example/z>.")
    assert [c.url for c in report_urls(text)] == [
        "https://a.example/x", "https://b.example/y", "https://en.example/wiki/Foo_(bar)",
        "https://c.example/z"]
    # tracking parameters and a trailing slash do not make a second page
    assert len(report_urls("https://d.example/p/?utm_source=x and https://www.d.example/p")) == 1


def test_a_quote_reaches_the_pages_cited_beside_it():
    quotes = {q["quote"]: q["urls"] for q in report_quotes(REPORT)}
    assert quotes["Crews began site work on the Alder Campus on 20 July 2026"] == \
        ["https://county.example/alder"]
    assert quotes["construction of the Birch Campus started in August"] == \
        ["https://gazette.example/birch"]


# ------------------------------------------------------------------ preparing


def test_a_report_is_read_page_by_page_and_its_quotes_checked(store, schema, world, pages,
                                                              tmp_path):
    org, sites, _ = world
    sc = scope(store, schema, org)
    held = store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    r = prepare_report(store, schema, sc, REPORT, out=tmp_path / "run", report_file="r.md")
    assert r["counts"]["urls"] == 4 and r["counts"]["read"] == 2
    assert r["counts"]["found"] == 1 and r["counts"]["not_found"] == 1
    text = render_prepared(r)
    assert "“construction of the Birch Campus started in August”" in \
        text.split("not on the page they cite")[1]
    assert "NOT READ: https://courier.example/cedar returned 403" in text
    alder = next(p for p in r["pages"] if p["url"].endswith("alder"))
    assert alder["names"] == ["Alder Campus"]
    # the pages are saved, and the skeleton has one document per page read
    skel = json.loads((tmp_path / "run" / "results.json").read_text())
    assert [d["url"] for d in skel["documents"]] == ["https://county.example/alder",
                                                     "https://gazette.example/birch"]
    assert "Crews began site work" in open(skel["documents"][0]["text_file"]).read()
    assert {l["url"] for l in skel["leads"]} == {"https://courier.example/cedar",
                                                 "https://tracker.example/kilbrae"}
    assert skel["report_file"] == "r.md"
    # and nothing reached the graph
    assert store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == held


def test_a_page_that_needs_a_browser_is_not_read(store, schema, world, monkeypatch,
                                                   tmp_path):
    org, _, _ = world
    sc = scope(store, schema, org)
    monkeypatch.setattr(fetching, "READER", lambda url, t, m: "<title>Register</title>Loading...")
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    r = prepare_report(store, schema, sc, "See https://register.example/filing.")
    assert r["counts"]["unread"] == 1 and "needs a browser" in r["pages"][0]["why"]


def test_checking_a_report_needs_fetch_record(store, schema, world, tmp_path):
    org, _, _ = world
    sc = scope(store, schema, org)
    with pytest.raises(ReportError, match="fetch: record"):
        prepare_report(store, schema, sc, REPORT, cfg=load_config())
    with pytest.raises(ReportError, match="cites no URL"):
        (tmp_path / "analects.yaml").write_text("fetch: record\n")
        prepare_report(store, schema, sc, "Alder is big.")


# ----------------------------------------------------------------- accounting


def test_every_url_is_accounted_for_in_the_first_place_that_holds_it():
    a = account({"documents": [{"url": "https://county.example/alder/"}],
                 "leads": [{"text": "the Courier: https://courier.example/cedar"}],
                 "skipped": [{"url": "https://tracker.example/kilbrae", "why": "pointers"}]},
                REPORT)
    assert a["documents"] == 1 and a["leads"] == 1 and a["skipped"] == 1
    assert [x["url"] for x in a["left_over"]] == ["https://gazette.example/birch"]


def test_a_url_nothing_took_is_kept_as_a_lead(store, schema, world, pages, tmp_path):
    org, sites, _ = world
    sc = scope(store, schema, org)
    out = sweep_record(store, schema, sc, {
        "report": REPORT,
        "documents": [{"url": "https://county.example/alder", "source_type": "official_record",
                       "text": PAGES["https://county.example/alder"],
                       "mentions": [{"entity_text": "Alder Campus", "type": "data_center",
                                     "property": "status", "value": "construction",
                                     "valid_from": "2026-07-20", "locator": "p1",
                                     "quote": "Crews began site work on the Alder Campus"}]},
                      {"url": "https://gazette.example/birch", "source_type": "reporting",
                       "mentions": []}],
        "skipped": [{"url": "https://tracker.example/kilbrae", "why": "pointers only"}]},
        cfg=load_config())
    acc = out["report_account"]
    assert acc["documents"] == 2 and acc["skipped"] == 1
    assert [x["url"] for x in acc["left_over"]] == ["https://courier.example/cedar"]
    lead = next(l for l in out["leads"] if "courier" in l["text"])
    assert lead["text"].startswith("cited in the report, not recorded: Cedar: the Courier")
    assert out["documents"][1] == {"url": "https://gazette.example/birch",
                                   "nothing_recorded": True}
    from analects.core.writes import merge
    merge(store, all_=True, schema=schema, policy="auto")
    assert "courier.example/cedar" in render_research_prompt(research_prompt(store, schema, sc))


def test_a_skip_says_why(store, schema, world):
    org, _, _ = world
    sc = scope(store, schema, org)
    with pytest.raises(WriteError, match="why it was not recorded"):
        sweep_record(store, schema, sc, {"skipped": [{"url": "https://x.example/"}]})


def test_a_record_without_a_report_is_unchanged(store, schema, world):
    org, _, _ = world
    sc = scope(store, schema, org)
    out = sweep_record(store, schema, sc, {"checked": [{"channel": "newsroom"}]})
    assert out["report_account"] is None and out["leads"] == []


# ------------------------------------------------------------------ surfaces


def test_cli_and_mcp_check_a_report_alike(store, schema, world, pages, tmp_path):
    org, _, _ = world
    sc = scope(store, schema, org)
    f = tmp_path / "report.md"
    f.write_text(REPORT)
    out = CliRunner().invoke(app, ["check", "--report", str(f), "--scope", sc,
                                   "--out", str(tmp_path / "run")])
    assert out.exit_code == 0, out.output
    via = handle_check("report", report=REPORT, scope=sc)
    assert via["ok"] and via["counts"] == {"urls": 4, "read": 2, "unread": 2, "found": 1,
                                           "not_found": 1, "no_page": 0}
    assert via["text"].splitlines()[:2] == out.output.splitlines()[:2]
    assert "Crews began site work" in via["pages"][0]["text"]
    # --report stands on its own; without it, check still needs its three options
    bare = CliRunner().invoke(app, ["check", "--report", str(f)])
    assert bare.exit_code != 0 and "--scope" in bare.output
    plain = CliRunner().invoke(app, ["check", "--source", "https://x.example"])
    assert plain.exit_code != 0 and "--mentions" in plain.output


def test_a_quote_is_checked_as_a_report_writes_quotes():
    """Found on real reports: an ellipsis joins two passages, the closing
    punctuation is the report's, and a short quotation must not pair with the
    next one's opening mark."""
    from analects.core.report import quote_on
    page = ("Abilene Building 9 Core & Shell. 617 FM 2404 Abilene, TX 79601. "
            "“We plan to operate on a long-term basis in partnership with Google,” "
            "said the representative. DPR Construction , Southland Industries , and Rosendin")
    assert quote_on("Abilene Building 9 … 617 FM 2404 Abilene, TX 79601", page)
    assert quote_on("We plan to operate on a long-term basis in partnership with Google.", page)
    assert quote_on("DPR Construction, Southland Industries, and Rosendin", page)
    assert not quote_on("Abilene Building 9 … 900 FM 2404 Abilene", page)
    quotes = [q["quote"] for q in report_quotes(
        'not cleanly "cancelled"). KALiNA withdrew the "Lone Pine Energy Centre" project')]
    assert quotes == ["Lone Pine Energy Centre"]


def test_a_search_that_confirmed_what_we_hold_is_not_sent_out_again(store, schema, world):
    from tests.unit.test_research import with_a_gap
    org, sites, _ = world
    sc = scope(store, schema, org)
    with_a_gap(store, schema, sites)
    assert (sites["Alder"], "status") in {(t["entity"], t["property"])
                                          for t in research_prompt(store, schema, sc)["tasks"]}
    sweep_record(store, schema, sc, {"outcomes": [{
        "entity": sites["Alder"], "property": "status", "outcome": "confirmed",
        "note": "the county's minutes say the same"}]})
    p = research_prompt(store, schema, sc)
    assert (sites["Alder"], "status") not in {(t["entity"], t["property"]) for t in p["tasks"]}
    assert "status: confirmed" in render_research_prompt(p).split("ALREADY TRIED —")[-1]


def test_a_quote_is_only_not_found_when_every_page_it_cites_was_read(store, schema, world,
                                                                    pages, tmp_path):
    org, _, _ = world
    sc = scope(store, schema, org)
    text = ('- Two pages: "a sentence neither readable page contains at all" '
            "https://county.example/alder https://courier.example/cedar\n")
    r = prepare_report(store, schema, sc, text)
    assert [q["status"] for q in r["quotes"]] == ["no_page"]     # the Courier was unread
