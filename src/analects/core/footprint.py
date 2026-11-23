"""What making a scope's data cost, estimated from what its runs disclosed (D60).

The disclosures (`usage.py`) are what was done. This turns them into energy,
CO2e and water, on every read and never stored: the figures it multiplies by
are thin and will improve, and a stored estimate would outlive them.

- **Two methods, always shown apart.** EcoLogits on output tokens is the
  floor: an open, peer-reviewed method, but one that does not count input
  yet. analects' own term counts input — fresh, read from a cache, written to one
  — from the cited figures in `footprint.yaml`. An agent's run is almost all
  input, so the two differ by orders of magnitude, and a reader sees both.
- **Ranges, never one number.** Low, central and high, all the way through.
- **Coverage first.** A run disclosed as "not known" is counted as a run and
  given no tokens. What it might have used is shown apart, labelled as an
  extrapolation from the runs that did say.
- **What is not counted is said every time.**

EcoLogits is an optional extra (`uv sync --extra footprint`). Without it the
floor reads "not computed" and the input term still stands.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from .store import Store
from .usage import COLUMNS, usage_rows

LEVELS = ("low", "central", "high")
MEASURES = ("energy_wh", "co2_g", "water_l")


@lru_cache(maxsize=1)
def coefficients() -> dict:
    return yaml.safe_load((Path(__file__).with_name("footprint.yaml")).read_text())


def _band(low: float, high: float) -> dict:
    return {"low": low, "central": (low + high) / 2, "high": high}


def _zero() -> dict:
    return {m: {lv: 0.0 for lv in LEVELS} for m in MEASURES}


def _add(into: dict, part: dict | None) -> None:
    if not part:
        return
    for m in MEASURES:
        for lv in LEVELS:
            into[m][lv] += part[m][lv]


def _where(provider: str | None, zone: str | None) -> dict:
    c = coefficients()
    p = c["providers"].get(provider or "") or c["unknown_provider"]
    z = zone or p["zone"]
    if z not in c["grids"]:
        raise ValueError(f"no grid figures for {z!r}: one of {', '.join(c['grids'])}")
    grid = c["grids"][z]
    return {"zone": z, "pue": p["pue"], "site_wue": p["wue"], "gwp": grid["gwp"],
            "grid_wue": grid["wue"]}


def input_term(row: dict, zone: str | None = None) -> dict | None:
    """analects' own term: input tokens by kind, times the cited figures."""
    counts = {k: row.get(COLUMNS[k]) for k in ("input", "cached_input", "cache_write")}
    if all(v is None for v in counts.values()):
        return None
    c = coefficients()["input"]
    where = _where(row.get("provider"), zone)
    out = {}
    for i, lv in enumerate(LEVELS):
        fresh = c["fresh"][lv]
        wh = ((counts["input"] or 0) * fresh
              + (counts["cached_input"] or 0) * fresh * c["cached"]["share_of_fresh"][lv]
              + (counts["cache_write"] or 0) * fresh * c["cache_write"]["share_of_fresh"][lv]
              ) / 1e6
        pue = (where["pue"][0], sum(where["pue"]) / 2, where["pue"][1])[i]
        wue = (where["site_wue"][0], sum(where["site_wue"]) / 2, where["site_wue"][1])[i]
        # as EcoLogits counts them: overhead on the energy, the grid's CO2e on
        # all of it, and water cooled on site plus water spent making the power
        out[lv] = {"energy_wh": wh * pue,
                   "co2_g": wh * pue * where["gwp"],
                   "water_l": wh / 1000 * (wue + pue * where["grid_wue"])}
    return {m: {lv: out[lv][m] for lv in LEVELS} for m in MEASURES} | {"zone": where["zone"]}


def _stand_in(model: str) -> dict | None:
    for s in coefficients()["stand_ins"]:
        if model == s["match"] or model.startswith(s["match"] + "-"):
            return s
    return None


def ecologits_version() -> str | None:
    try:
        from importlib.metadata import version
        return version("ecologits")
    except Exception:                                   # noqa: BLE001 - not installed
        return None


def floor(row: dict, zone: str | None = None) -> dict:
    """EcoLogits on the output tokens: what an open method counts today."""
    if row.get("output_tokens") is None:
        return {"error": "no output count disclosed"}
    if ecologits_version() is None:
        return {"error": "not computed: EcoLogits is not installed "
                         "(`uv sync --extra footprint`)"}
    import logging

    from ecologits.log import logger as ecologits_log
    from ecologits.tracers.utils import llm_impacts
    ecologits_log.setLevel(logging.ERROR)      # what it would warn of, the output says
    provider = (coefficients()["providers"].get(row.get("provider") or "") or {}).get(
        "ecologits")
    if provider is None:
        return {"error": f"EcoLogits has no provider {row.get('provider')!r}"}
    model, stand_in = row["model"], None
    requests = max(row.get("requests") or 1, 1)
    per = row["output_tokens"] / requests
    # EcoLogits takes the lesser of the latency given and its own model of it
    latency = (row["active_seconds"] / requests) if row.get("active_seconds") else 3600.0

    def ask(name: str):
        return llm_impacts(provider=provider, model_name=name,
                           output_token_count=max(round(per), 1), request_latency=latency,
                           electricity_mix_zone=_where(row.get("provider"), zone)["zone"])

    got = ask(model)
    if got.errors:
        stand_in = _stand_in(model)
        if stand_in is None:
            return {"error": f"EcoLogits {ecologits_version()} has no size for {model}, "
                             "and footprint.yaml names no stand-in"}
        got = ask(stand_in["as"])
        if got.errors:
            return {"error": "; ".join(e.message for e in got.errors)}
    scale = requests if row["output_tokens"] else 0
    out = {"energy_wh": _band(got.energy.value.min * 1000 * scale,
                              got.energy.value.max * 1000 * scale),
           "co2_g": _band(got.gwp.value.min * 1000 * scale, got.gwp.value.max * 1000 * scale),
           "water_l": _band(got.wcf.value.min * scale, got.wcf.value.max * scale)}
    if stand_in:
        out["stand_in"] = {"as": stand_in["as"], "why": " ".join(stand_in["why"].split())}
    return out


def _run_key(r: dict) -> tuple:
    """One run, however many disclosures describe it: a model added later to a
    sweep's disclosure joins that sweep's run."""
    if r["sweep_id"]:
        return ("sweep", r["sweep_id"])
    if r["about_changeset"]:
        return ("work", r["about_changeset"])
    return ("disclosed", r["changeset_id"], r["label"] or "")


def footprint(store: Store, scope: str, *, zone: str | None = None,
              also: list[str] | None = None, public: bool = False) -> dict[str, Any]:
    rows = usage_rows(store, scope, also, public=public)
    runs: dict[tuple, dict] = {}
    for r in rows:
        run = runs.setdefault(_run_key(r), {
            "label": r["label"], "sweep": r["sweep_id"], "about": r["about_changeset"],
            "by": r["contributor"] + (f"/{r['agent']}" if r["agent"] else ""),
            "recorded_at": r["created_at"], "started_at": r["started_at"],
            "work": r["work"], "part": r["part"], "models": []})
        run["started_at"] = min(filter(None, (run["started_at"], r["started_at"])),
                                default=None)
        fl, it = floor(r, zone), input_term(r, zone)
        run["models"].append({
            **{k: r[k] for k in ("provider", "model", "known", "basis", "requests", "note",
                                 "web_searches", "page_fetches", "active_seconds")},
            "tokens": {k: r[col] for k, col in COLUMNS.items()},
            "floor": fl, "input_term": it})

    tokens: dict[str, int | None] = {k: None for k in COLUMNS}     # None: nobody said
    totals = {"floor": _zero(), "input_term": _zero()}
    rejected = {"runs": 0, **_zero()}
    parts = {"research": {"runs": 0, **_zero()}, "tooling": {"runs": 0, **_zero()}}
    per_run: list[float] = []
    unknown = []
    for run in runs.values():
        told = any(m["tokens"][k] is not None for m in run["models"] for k in COLUMNS)
        run["disclosed"] = told
        run_total = _zero()
        for m in run["models"]:
            for k in COLUMNS:
                if m["tokens"][k] is not None:
                    tokens[k] = (tokens[k] or 0) + m["tokens"][k]
            if "error" not in m["floor"]:
                _add(totals["floor"], m["floor"])
                _add(run_total, m["floor"])
            _add(totals["input_term"], m["input_term"])
            _add(run_total, m["input_term"])
        run["total"] = run_total
        parts[run["part"]]["runs"] += 1
        _add(parts[run["part"]], run_total)
        if told and run["part"] == "research":
            per_run.append(run_total["energy_wh"]["central"])
        elif not told:
            unknown.append({"label": run["label"], "by": run["by"],
                            "models": [m["model"] for m in run["models"]],
                            "tools": sum((m["web_searches"] or 0) + (m["page_fetches"] or 0)
                                         for m in run["models"])})
        if run["work"] == "rejected":
            rejected["runs"] += 1
            _add(rejected, run_total)
    total = _zero()
    _add(total, totals["floor"])
    _add(total, totals["input_term"])
    extrapolated = None
    if unknown and per_run:
        typical = median(per_run)
        extrapolated = {"runs": len(unknown), "energy_wh": typical * len(unknown),
                        "method": "the median disclosed run on this scope, per run not known"}
    c = coefficients()
    return {"scope": scope, "zone": zone,
            "coverage": {"runs": len(runs), "disclosed": sum(r["disclosed"] for r in runs.values()),
                         "unknown": unknown},
            "tokens": tokens, "floor": totals["floor"], "input_term": totals["input_term"],
            "total": total, "rejected": rejected if rejected["runs"] else None,
            "parts": parts,
            "extrapolated": extrapolated,
            "runs": sorted(runs.values(), key=lambda r: (r["part"] == "tooling",
                                                         r["started_at"] or r["recorded_at"])),
            "method": {"version": c["version"], "ecologits": ecologits_version(),
                       "ecologits_pinned": c["ecologits"], "input": c["input"],
                       "sources": c["sources"]},
            "not_counted": c["not_counted"]}


def _wh(x: float) -> str:
    if x >= 1000:
        return f"{x / 1000:.1f} kWh"
    if x >= 10:
        return f"{x:.0f} Wh"
    return f"{x:.2g} Wh"


def _g(x: float) -> str:
    return f"{x / 1000:.1f} kg" if x >= 1000 else f"{x:.2g} g" if x < 10 else f"{x:.0f} g"


def _l(x: float) -> str:
    return f"{x:.2g} L" if x < 10 else f"{x:.0f} L"


def span(band: dict, fmt=_wh) -> str:
    return f"{fmt(band['low'])}–{fmt(band['high'])} (central {fmt(band['central'])})"


def _tok(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e4 else str(n)


def render_footprint(fp: dict) -> str:
    cov = fp["coverage"]
    lines = [f"footprint of {fp['scope']} — estimated, from what each run disclosed (D60)"
             + (f"; every run counted on the {fp['zone']} grid" if fp.get("zone") else ""),
             f"  runs: {cov['runs']}, {cov['disclosed']} with token counts"
             + (f", {len(cov['unknown'])} not known" if cov["unknown"] else "")]
    if not cov["runs"]:
        lines.append("  no run has disclosed what it used: `analects usage add`, or `run.usage` in "
                     "a sweep's results")
        return "\n".join(lines)
    t = fp["tokens"]
    said = [f"{_tok(t[k])} {what}" for k, what in (
        ("input", "fresh input"), ("cached_input", "read from a cache"),
        ("cache_write", "written to a cache"), ("output", "output")) if t[k] is not None]
    lines.append("  tokens: " + (", ".join(said) or "none disclosed"))
    lines += ["", "  energy        " + span(fp["total"]["energy_wh"]),
              "    of which output (EcoLogits floor)  " + span(fp["floor"]["energy_wh"]),
              "    of which input (analects' own term)     " + span(fp["input_term"]["energy_wh"])]
    if fp["parts"]["tooling"]["runs"]:
        r, t_ = fp["parts"]["research"], fp["parts"]["tooling"]
        lines += [f"    of which research ({r['runs']} run(s))  " + span(r["energy_wh"]),
                  f"    of which tooling ({t_['runs']} session(s), mostly building the tool, "
                  "not this data)  " + span(t_["energy_wh"])]
    lines += ["  CO2e          " + span(fp["total"]["co2_g"], _g),
              "  water         " + span(fp["total"]["water_l"], _l)]
    if fp.get("rejected"):
        lines.append(f"  of it, spent on work later rejected ({fp['rejected']['runs']} run(s)): "
                     + span(fp["rejected"]["energy_wh"]))
    for u in cov["unknown"]:
        lines.append(f"  not known: {u['label'] or 'a run'} by {u['by']} "
                     f"({', '.join(u['models'])}"
                     + (f", {u['tools']} tool calls" if u["tools"] else "") + ")")
    if fp.get("extrapolated"):
        e = fp["extrapolated"]
        lines.append(f"  if the {e['runs']} run(s) not known were like the median disclosed "
                     f"one: about {_wh(e['energy_wh'])} more (an extrapolation, not a count)")
    lines += ["", "  runs"]
    for run in fp["runs"]:
        when = (run["started_at"] or run["recorded_at"] or "")[:10]
        lines.append(f"    {when}  {run['label'] or run['sweep'] or 'a run'}  by {run['by']}"
                     + ("  [tooling]" if run["part"] == "tooling" else "")
                     + (f"  [work {run['work']}]" if run["work"] == "rejected" else ""))
        for m in run["models"]:
            tk = m["tokens"]
            counts = ", ".join(f"{_tok(tk[k])} {k.replace('_', ' ')}"
                               for k in ("input", "cached_input", "cache_write", "output")
                               if tk[k] is not None)
            lines.append(f"      {m['model']} ({m['known']}): {counts or 'no counts'}")
            if "error" in m["floor"] and tk["output"] is not None:
                lines.append(f"        floor: {m['floor']['error']}")
    stand = sorted({(m["model"], m["floor"]["stand_in"]["as"], m["floor"]["stand_in"]["why"])
                    for r in fp["runs"] for m in r["models"] if m["floor"].get("stand_in")})
    if stand:
        lines.append("")
    for model, as_, why in stand:
        lines.append(f"  {model} is counted as {as_} for the floor: {why}")
    meth = fp["method"]
    lines += ["", f"  method {meth['version']}: EcoLogits "
              f"{meth['ecologits'] or 'not installed'} on output; input at "
              f"{meth['input']['fresh']['low']}–{meth['input']['fresh']['high']} Wh per "
              "million fresh tokens, a cached token at "
              f"{meth['input']['cached']['share_of_fresh']['low']:.0%}–"
              f"{meth['input']['cached']['share_of_fresh']['high']:.0%} of that "
              "(sources: analects footprint --json)",
              "  not counted: " + "; ".join(fp["not_counted"])]
    return "\n".join(lines)
