"""The demos are part of the product, so they are tested like it.

Each demo is a shell script driving the real `analects` CLI against a fresh graph
built from the captured sources. These tests run them end to end and check the
beats the narration promises actually happen — a demo whose story says "refused"
over output that says "created" is worse than no demo at all.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEMOS = ROOT / "examples"
ANALECTS = Path(sys.executable).parent / "analects"


def run_demo(name: str, tmp_path: Path) -> str:
    env = {**os.environ, "ANALECTS": str(ANALECTS), "ANALECTS_DEMO_DIR": str(tmp_path / "work")}
    for leak in ("ANALECTS_DB", "ANALECTS_CONFIG"):
        env.pop(leak, None)
    done = subprocess.run(["bash", str(DEMOS / name)], env=env, cwd=ROOT,
                          capture_output=True, text=True, timeout=600)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    assert "Traceback" not in out, out[-3000:]
    assert "error:" not in out, out[-3000:]
    return out


@pytest.fixture(scope="module")
def uk(tmp_path_factory):
    return run_demo("uk-data-centres.sh", tmp_path_factory.mktemp("uk"))


@pytest.fixture(scope="module")
def mp(tmp_path_factory):
    return run_demo("mp-interests.sh", tmp_path_factory.mktemp("mp"))


# --------------------------------------------------------- UK data centres


def test_the_headline_figure_is_refused_because_the_page_does_not_say_it(uk):
    assert "refused 1  new 2" in uk
    assert "Ravenscraig capex=GBP 3.9bn" in uk


def test_the_campus_lands_from_the_developers_own_words(uk):
    assert "it_power_mw  550 MW" in uk


def test_apatura_holds_eighteen_connections_and_none_is_the_campus(uk):
    assert "(18 matches)" in uk
    assert "(2 matches)" in uk          # the two Newarthill connections


def test_the_false_friend_is_shown_not_asserted(uk):
    assert "(61 matches)" in uk


def test_the_graph_says_no_and_how_hard_it_looked(uk):
    assert uk.count("no connection within 4 hops") == 2


def test_the_open_question_reaches_the_next_sessions_brief(uk):
    """Found while writing the demo: the defer was staged and never merged, so
    the brief said 'nothing needs attention' under a punchline claiming otherwise."""
    brief = uk.split("$ analects brief Ravenscraig", 1)[1]
    assert "deferred:" in brief and "Which grid connection" in brief
    assert "truth [inference" in brief


def test_the_uk_archive_proves_itself(uk):
    assert "every quote is still present in a capture of its source" in uk


# ------------------------------------------------------------------- MP


def test_the_chain_crosses_two_registers(mp):
    assert "2 hops" in mp
    assert "──▶ declared" in mp and "──▶ donor" in mp


def test_the_company_number_is_confirmed_by_both_registers(mp):
    assert "companies_house_id  07078429  (0.98, 2 sources)" in mp


def test_on_the_day_the_money_arrived_he_was_labour(mp):
    as_of = mp.split("--as-of 2026-01-10", 1)[1].split("━━", 1)[0]
    assert "party                 Labour" in as_of
    assert "Neil Hudgell" not in as_of, "declared twelve days later"


def test_the_party_change_is_history_not_an_overwrite(mp):
    assert "Independent  valid 2026-03-31" in mp
    assert "Labour  valid 2010-05-06–2026-03-31" in mp


def test_speaking_from_the_chair_is_reported_not_stored(mp):
    assert "skipped 6" in mp and "keeping order is not a statement of view" in mp


def test_the_mp_archive_proves_itself(mp):
    assert "every quote is still present in a capture of its source" in mp


# ------------------------------------------------------------- hygiene


def test_a_demo_never_touches_your_own_graph(tmp_path, monkeypatch):
    """The scripts must build in their own directory, not ./graph.db."""
    text = (DEMOS / "_lib.sh").read_text()
    assert 'export ANALECTS_DB="$WORK/graph.db"' in text
    assert 'export ANALECTS_CONFIG="$WORK/analects.yaml"' in text
