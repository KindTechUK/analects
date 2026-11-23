"""Reading a run's usage out of the logs a tool keeps (D60).

A convenience, never the contract: each reader turns one tool's log into the
disclosure `usage.check_usage` takes, for the person to look at before it is
recorded. A run in a tool with no reader is disclosed by hand, in the same shape.

- **claude-code:** a Claude Code session log (`~/.claude/projects/…/*.jsonl`,
  and a subagent's under `subagents/`). One API response is written as several
  lines, so responses are counted once, by message id. Input and cache counts
  are exact. A line is written before its response finishes, so the output
  count on a line is often a first figure: where no line of a response carries
  its final count, the output is estimated from the text the response wrote,
  and the disclosure says so. Reasoning the log does not keep is not counted.
- **gemini-cli:** Gemini CLI's local telemetry file (`telemetry.outfile`), whose
  `gemini_cli.api_response` records carry token counts.
- **api:** saved API responses, one JSON object a line, from Anthropic, OpenAI
  (Chat Completions or Responses) or Gemini: each provider's own usage fields.

Nothing but counts leaves a reader: no text, no path, no prompt.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .usage import provider_of
from .writes import WriteError

#: Gaps between a session's lines longer than this are time away, not work.
IDLE_SECONDS = 300
#: Characters per token, for an output the log kept only the text of.
CHARS_PER_TOKEN = 4

READERS = ("claude-code", "gemini-cli", "api")


def read_usage(reader: str, paths: Iterable[Path | str], *, since: str | None = None,
               until: str | None = None) -> list[dict]:
    paths = [Path(p) for p in paths]
    for p in paths:
        if not p.is_file():
            raise WriteError(f"no file {p}")
    if reader == "claude-code":
        return claude_code(paths, since=since, until=until)
    if reader == "gemini-cli":
        return gemini_cli(paths, since=since, until=until)
    if reader == "api":
        return api_responses(paths)
    raise WriteError(f"no reader {reader!r}: one of {', '.join(READERS)}")


def _within(ts: str | None, since: str | None, until: str | None) -> bool:
    if ts is None:
        return since is None and until is None
    return (since is None or ts >= since) and (until is None or ts < until)


def _active(stamps: list[str]) -> float:
    times = sorted(datetime.fromisoformat(s.replace("Z", "+00:00")) for s in stamps)
    return round(sum(min((b - a).total_seconds(), IDLE_SECONDS)
                     for a, b in zip(times, times[1:])), 1)


def _entry(model: str, t: dict, *, known: str, basis: str, note: str | None,
           stamps: list[str]) -> dict:
    return {"provider": provider_of(model), "model": model, "known": known, "basis": basis,
            "requests": t["requests"],
            "tokens": {k: t[k] for k in ("input", "cached_input", "cache_write", "output",
                                         "reasoning")},
            "tools": {"web_searches": t["web_searches"], "page_fetches": t["page_fetches"]},
            "active_seconds": _active(stamps) if len(stamps) > 1 else None,
            "started_at": min(stamps) if stamps else None,
            "ended_at": max(stamps) if stamps else None,
            **({"note": note} if note else {})}


def _zero() -> dict:
    return {"requests": 0, "input": 0, "cached_input": 0, "cache_write": 0, "output": 0,
            "reasoning": None, "web_searches": 0, "page_fetches": 0}


def claude_code(paths: list[Path], *, since: str | None = None,
                until: str | None = None) -> list[dict]:
    responses: dict[str, dict] = {}
    tools_seen: set[str] = set()
    stamps: dict[str, list[str]] = {}
    for path in paths:
        for line in path.open(encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            m = r.get("message")
            if r.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
                continue
            model = m.get("model") or ""
            if not model or model.startswith("<"):          # "<synthetic>": no model ran
                continue
            ts = r.get("timestamp")
            if not _within(ts, since, until):
                continue
            key = m.get("id") or r.get("requestId") or r.get("uuid")
            resp = responses.setdefault(key, {"model": model, "usage": {}, "final": None,
                                              "chars": 0, "search": 0, "fetch": 0})
            u = m["usage"]
            for k in ("input_tokens", "cache_read_input_tokens",
                      "cache_creation_input_tokens"):
                resp["usage"][k] = max(resp["usage"].get(k, 0), u.get(k) or 0)
            if m.get("stop_reason"):                      # the line with the final count
                resp["final"] = u.get("output_tokens") or 0
                server = u.get("server_tool_use") or {}
                resp["search"] = max(resp["search"], server.get("web_search_requests") or 0)
                resp["fetch"] = max(resp["fetch"], server.get("web_fetch_requests") or 0)
            resp.setdefault("first_output", u.get("output_tokens") or 0)
            for block in m.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text":
                    resp["chars"] += len(block.get("text") or "")
                elif block.get("type") == "tool_use":
                    resp["chars"] += len(json.dumps(block.get("input") or {}))
                    if block.get("id") not in tools_seen:
                        tools_seen.add(block.get("id"))
                        if block.get("name") == "WebSearch":
                            resp["search"] += 1
                        elif block.get("name") == "WebFetch":
                            resp["fetch"] += 1
            if ts:
                stamps.setdefault(model, []).append(ts)

    by_model: dict[str, dict] = {}
    guessed: dict[str, list[int]] = {}
    for resp in responses.values():
        t = by_model.setdefault(resp["model"], _zero())
        g = guessed.setdefault(resp["model"], [0, 0])
        t["requests"] += 1
        t["input"] += resp["usage"].get("input_tokens", 0)
        t["cached_input"] += resp["usage"].get("cache_read_input_tokens", 0)
        t["cache_write"] += resp["usage"].get("cache_creation_input_tokens", 0)
        if resp["final"] is not None:
            t["output"] += resp["final"]
        else:
            g[0] += 1
            t["output"] += max(resp["first_output"], round(resp["chars"] / CHARS_PER_TOKEN))
        g[1] += 1
        t["web_searches"] += resp["search"]
        t["page_fetches"] += resp["fetch"]
    out = []
    for model, t in sorted(by_model.items()):
        estimated, total = guessed[model]
        note = ("input and cache counts are from the log; output is the final count for "
                f"{total - estimated} of {total} responses and, for the other {estimated}, "
                f"estimated from the text they wrote ({CHARS_PER_TOKEN} characters a token), "
                "since the log kept only a first count; reasoning the log does not keep is "
                "not counted") if estimated else None
        out.append(_entry(model, t, known="estimated" if estimated else "measured",
                          basis="Claude Code session log: usage fields per response",
                          note=note, stamps=stamps.get(model, [])))
    return out


def _number(block: str, key: str) -> int:
    """A number following a name, in JSON or in a printed object."""
    m = re.search(rf"['\"]?{key}['\"]?\s*[:=]\s*(\d+)", block)
    return int(m.group(1)) if m else 0


def gemini_cli(paths: list[Path], *, since: str | None = None,
               until: str | None = None) -> list[dict]:
    """Gemini CLI telemetry: each `gemini_cli.api_response` record, however the
    file lays it out (JSON, or the console exporter's printed objects)."""
    by_model: dict[str, dict] = {}
    stamps: dict[str, list[str]] = {}
    for path in paths:
        text = path.read_text(encoding="utf-8")
        starts = [m.start() for m in re.finditer(r"gemini_cli\.api_response", text)]
        for i, start in enumerate(starts):
            block = text[start:starts[i + 1] if i + 1 < len(starts) else len(text)]
            model_m = re.search(r"['\"]?model['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]", block)
            if not model_m:
                continue
            ts_m = re.search(r"['\"]?event\.timestamp['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]", block)
            ts = ts_m.group(1) if ts_m else None
            if not _within(ts, since, until):
                continue
            model = model_m.group(1)
            t = by_model.setdefault(model, _zero())
            prompt = _number(block, "input_token_count")
            cached = _number(block, "cached_content_token_count")
            thoughts = _number(block, "thoughts_token_count")
            t["requests"] += 1
            t["input"] += max(prompt - cached, 0) + _number(block, "tool_token_count")
            t["cached_input"] += cached
            t["output"] += _number(block, "output_token_count") + thoughts
            t["reasoning"] = (t["reasoning"] or 0) + thoughts
            t["web_searches"], t["page_fetches"] = None, None
            if ts:
                stamps.setdefault(model, []).append(ts)
    return [_entry(model, {**t, "cache_write": None}, known="measured",
                   basis="Gemini CLI telemetry: api_response token counts", note=None,
                   stamps=stamps.get(model, []))
            for model, t in sorted(by_model.items())]


def _api_usage(obj: dict) -> tuple[str, dict] | None:
    """One saved response's model and counts, in whichever provider's shape."""
    obj = obj.get("response") if isinstance(obj.get("response"), dict) else obj
    if "usageMetadata" in obj:                                   # Gemini
        u = obj["usageMetadata"]
        cached = u.get("cachedContentTokenCount") or 0
        thoughts = u.get("thoughtsTokenCount") or 0
        return obj.get("modelVersion") or "gemini", {
            "input": max((u.get("promptTokenCount") or 0) - cached, 0)
            + (u.get("toolUsePromptTokenCount") or 0),
            "cached_input": cached, "cache_write": None,
            "output": (u.get("candidatesTokenCount") or 0) + thoughts, "reasoning": thoughts}
    u = obj.get("usage")
    if not isinstance(u, dict):
        return None
    model = obj.get("model") or ""
    if "prompt_tokens" in u:                                     # OpenAI Chat Completions
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return model, {"input": u["prompt_tokens"] - cached, "cached_input": cached,
                       "cache_write": None, "output": u.get("completion_tokens") or 0,
                       "reasoning": (u.get("completion_tokens_details") or {})
                       .get("reasoning_tokens")}
    if "input_tokens_details" in u or obj.get("object") == "response":   # OpenAI Responses
        cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
        return model, {"input": (u.get("input_tokens") or 0) - cached, "cached_input": cached,
                       "cache_write": None, "output": u.get("output_tokens") or 0,
                       "reasoning": (u.get("output_tokens_details") or {})
                       .get("reasoning_tokens")}
    if "input_tokens" in u:                                      # Anthropic
        server = u.get("server_tool_use") or {}
        return model, {"input": u.get("input_tokens") or 0,
                       "cached_input": u.get("cache_read_input_tokens") or 0,
                       "cache_write": u.get("cache_creation_input_tokens") or 0,
                       "output": u.get("output_tokens") or 0, "reasoning": None,
                       "web_searches": server.get("web_search_requests") or 0,
                       "page_fetches": server.get("web_fetch_requests") or 0}
    return None


def api_responses(paths: list[Path]) -> list[dict]:
    by_model: dict[str, dict] = {}
    for path in paths:
        for n, line in enumerate(path.open(encoding="utf-8"), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise WriteError(f"{path.name} line {n} is not JSON: one response a line") \
                    from exc
            got = _api_usage(obj) if isinstance(obj, dict) else None
            if got is None:
                continue
            model, u = got
            t = by_model.setdefault(model, {**_zero(), "cache_write": None,
                                            "web_searches": None, "page_fetches": None})
            t["requests"] += 1
            for k in ("input", "cached_input", "cache_write", "output", "reasoning",
                      "web_searches", "page_fetches"):
                if u.get(k) is not None:
                    t[k] = (t[k] or 0) + u[k]
    return [_entry(model, t, known="measured",
                   basis="saved API responses: the provider's usage fields", note=None,
                   stamps=[])
            for model, t in sorted(by_model.items())]


def as_disclosure(entries: list[dict[str, Any]]) -> str:
    return json.dumps(entries, indent=1, ensure_ascii=False)
