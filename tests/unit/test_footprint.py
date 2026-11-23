"""Slice 35: what making a scope's data cost, as ranges, from what runs disclosed (D60).

Two methods, never blended: EcoLogits on output tokens, the floor, and analects'
own term for input, from cited figures. An agent's run is almost all input, so
they differ by orders of magnitude, and a reader must see both. Invented runs.
"""

from __future__ import annotations

import pytest

from analects.core import footprint as fpm
from analects.core.footprint import coefficients, floor, footprint, input_term, render_footprint
from analects.core.scopes import sweep_record
from analects.core.usage import check_usage, usage_add
from analects.core.writes import reject

from .test_scopes import kilbrae, world                           # noqa: F401
from .test_scottish_planning import imported, portals, scotland   # noqa: F401
from .test_usage import APP_RUN, CLI_RUN


def row(**tokens):
    return check_usage({"provider": "anthropic", "model": "claude-opus-4-8",
                        "known": "measured", "requests": 10, "tokens": tokens})[0]


def test_every_figure_it_multiplies_by_cites_its_source():
    c = coefficients()
    for part in ("fresh", "cached", "cache_write"):
        for s in c["input"][part]["sources"]:
            src = c["sources"][s]
            assert src["url"].startswith("https://") and src["quote"].strip()
    fresh = c["input"]["fresh"]
    assert fresh["low"] <= fresh["central"] <= fresh["high"]


def test_the_input_term_is_tokens_times_the_cited_figures():
    t = input_term(row(input=1_000_000))
    # 200–400 Wh a million fresh tokens, times Anthropic's overhead in EcoLogits (1.09–1.14)
    assert t["energy_wh"]["low"] == pytest.approx(200 * 1.09)
    assert t["energy_wh"]["high"] == pytest.approx(400 * 1.14)
    cached = input_term(row(cached_input=1_000_000))["energy_wh"]
    assert cached["central"] == pytest.approx(390 * 0.10 * (1.09 + 1.14) / 2)
    assert cached["low"] < cached["central"] < cached["high"]
    assert input_term(row(output=5)) is None or input_term(row(output=5))["energy_wh"][
        "high"] == 0
    # CO2e follows the grid: the same run on Britain's grid is lower than on the USA's
    gbr = input_term(row(input=1_000_000), zone="GBR")["co2_g"]["central"]
    assert gbr < input_term(row(input=1_000_000))["co2_g"]["central"]


def test_the_floor_is_ecologits_and_says_when_it_stands_one_model_in_for_another():
    got = floor(row(output=10_000))
    assert got["energy_wh"]["low"] > 0 and "stand_in" not in got
    newer = floor(check_usage({"provider": "anthropic", "model": "claude-opus-5-5",
                               "known": "measured", "requests": 10,
                               "tokens": {"output": 10_000}})[0])
    assert newer["stand_in"]["as"] == "claude-opus-4-8"
    assert newer["energy_wh"]["central"] == pytest.approx(got["energy_wh"]["central"])
    unsized = floor(check_usage({"provider": "anthropic", "model": "claude-example-4",
                                 "known": "measured", "tokens": {"output": 10}})[0])
    assert "no size for claude-example-4" in unsized["error"]


def test_without_ecologits_the_floor_says_so(monkeypatch):
    monkeypatch.setattr(fpm, "ecologits_version", lambda: None)
    assert "not computed" in floor(row(output=10_000))["error"]


def test_a_scope_counts_runs_first_and_never_guesses_one_not_known(store, schema,
                                                                   world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    usage_add(store, schema, "kilbrae-sites", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="operators")
    usage_add(store, schema, "kilbrae-sites", APP_RUN, label="a chat app")
    fp = footprint(store, "kilbrae-sites")
    assert fp["coverage"]["runs"] == 2 and fp["coverage"]["disclosed"] == 1
    assert fp["tokens"]["cached_input"] == 3_000_000
    total = fp["total"]["energy_wh"]
    assert total["low"] <= total["central"] <= total["high"]
    # input dwarfs output for an agent's run: analects' term is most of it
    assert fp["input_term"]["energy_wh"]["central"] > fp["floor"]["energy_wh"]["central"]
    # the run not known is shown apart, as an extrapolation, not added in
    assert fp["extrapolated"]["runs"] == 1
    assert fp["extrapolated"]["energy_wh"] == pytest.approx(total["central"])
    text = render_footprint(fp)
    assert "1 not known" in text and "an extrapolation, not a count" in text
    assert "not counted:" in text


def test_work_later_rejected_still_used_energy(store, schema, world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = sweep_record(store, schema, "kilbrae-sites", {
        "new_channels": [{"name": "newsroom", "kind": "newsroom"}],
        "checked": [{"channel": "newsroom"}],
        "documents": [{"url": "https://kilbrae.example/news/1", "source_type":
                       "press_release", "text": "Kilbrae says Alder Campus will draw 90 MW.",
                       "mentions": [{"entity_text": "Alder Campus", "type": "data_center",
                                     "property": "it_power_mw", "value": "90",
                                     "quote": "Alder Campus will draw 90 MW",
                                     "locator": "p1"}]}],
        "run": {"usage": [{**CLI_RUN, "model": "claude-opus-4-8"}]}})
    # every row the run staged is rejected, as `analects revert` leaves them
    staged = [r.id for t in ("claims", "events") for r in store.query(
        f"SELECT id FROM {t} WHERE changeset_id=? AND status='staged'", (out["changeset"],))]
    assert staged
    for id_ in staged:
        reject(store, id_, why="not what the page says")
    fp = footprint(store, "kilbrae-sites")
    assert fp["rejected"]["runs"] == 1
    assert fp["rejected"]["energy_wh"]["central"] == pytest.approx(
        fp["total"]["energy_wh"]["central"])
    assert "spent on work later rejected" in render_footprint(fp)


def test_kgs_copy_of_ecologits_figures_matches_the_installed_version():
    from ecologits.electricity_mix_repository import electricity_mixes
    from ecologits.tracers.utils import PROVIDER_CONFIG_MAP
    c = coefficients()
    assert fpm.ecologits_version() == c["ecologits"]
    for zone, g in c["grids"].items():
        mix = electricity_mixes.find_electricity_mix(zone=zone)
        assert (mix.gwp, mix.wue) == pytest.approx((g["gwp"], g["wue"])), zone
    for name, p in c["providers"].items():
        cfg = PROVIDER_CONFIG_MAP[p["ecologits"]]
        low = lambda v: getattr(v, "min", v)                     # noqa: E731
        high = lambda v: getattr(v, "max", v)                    # noqa: E731
        assert (cfg.datacenter_location, low(cfg.datacenter_pue), high(cfg.datacenter_pue),
                low(cfg.datacenter_wue), high(cfg.datacenter_wue)) == \
            (p["zone"], *p["pue"], *p["wue"]), name


def test_a_session_that_mostly_built_the_tool_is_shown_apart(store, schema,
                                                             world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    usage_add(store, schema, "kilbrae-sites", {**CLI_RUN, "model": "claude-opus-4-8"},
              label="operators")
    usage_add(store, schema, "kilbrae-sites",
              {**CLI_RUN, "model": "claude-opus-4-8", "part": "tooling"},
              label="the session that recorded it, and built the tool")
    fp = footprint(store, "kilbrae-sites")
    research, tooling = fp["parts"]["research"], fp["parts"]["tooling"]
    assert (research["runs"], tooling["runs"]) == (1, 1)
    assert research["energy_wh"]["central"] + tooling["energy_wh"]["central"] == \
        pytest.approx(fp["total"]["energy_wh"]["central"])
    assert "of which tooling (1 session(s)" in render_footprint(fp)
    with pytest.raises(Exception, match="part is one of"):
        check_usage({**CLI_RUN, "part": "fun"})


def test_a_model_disclosed_later_for_a_sweep_joins_its_run(store, schema,
                                                           world):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    sw = sweep_record(store, schema, "kilbrae-sites", {
        "new_channels": [{"name": "newsroom", "kind": "newsroom"}],
        "checked": [{"channel": "newsroom"}], "run": {"usage": [CLI_RUN]}})
    usage_add(store, schema, "kilbrae-sites", APP_RUN, sweep=sw["sweep_id"])
    [run] = footprint(store, "kilbrae-sites")["runs"]
    assert [m["model"] for m in run["models"]] == ["claude-example-4", "gemini-example-pro"]



def test_the_site_says_what_it_cost_and_never_who_ran_it(store, schema, portals,  # noqa: F811
                                                         tmp_path):
    """Slice 35 on the public site: research runs in the headline, a session that
    also built the tool apart, and runs named by what they were (D60)."""
    import json

    from analects.core.site import build_site
    imported(store, schema, portals)
    scope = scotland(store, schema)
    usage_add(store, schema, scope, {**CLI_RUN, "model": "claude-opus-4-8"},
              label="a research run over the operators")
    usage_add(store, schema, scope, {**CLI_RUN, "model": "claude-opus-4-8", "part": "tooling"},
              label="the session that also built the tool")
    build_site(store, schema, tmp_path / "site", scope=scope)
    page = (tmp_path / "site" / "methods.html").read_text()
    assert "What it cost to make this" in page and "a research run over the operators" in page
    assert "Not in the figures above" in page and "simonpcouch.com" in page
    assert "tester" not in page                      # who ran it is not published
    assert "methods.html" in (tmp_path / "site" / "index.html").read_text()
    assert json.loads((tmp_path / "site" / "site.json").read_text())["footprint"]["runs"] == 2
