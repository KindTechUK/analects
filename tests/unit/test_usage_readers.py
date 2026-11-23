"""Slice 35: reading a run's usage out of the log a tool keeps (D60).

Conveniences, not the contract: each gives the same disclosure a person could
write by hand, counts only. Invented logs in each tool's shape.
"""

from __future__ import annotations

import json

import pytest

from analects.core.usage import check_usage
from analects.core.usage_readers import read_usage
from analects.core.writes import WriteError


def line(**kw) -> str:
    return json.dumps(kw) + "\n"


def claude_log(path):
    """Two responses, one written twice (as the log does), and a synthetic line."""
    msg = lambda id_, usage, content, stop=None: {                     # noqa: E731
        "id": id_, "model": "claude-example-4", "usage": usage, "content": content,
        "stop_reason": stop}
    path.write_text(
        line(type="user", timestamp="2026-09-28T10:00:00Z",
             message={"role": "user", "content": "SECRET PROMPT TEXT"})
        + line(type="assistant", timestamp="2026-09-28T10:00:05Z", message=msg(
            "m1", {"input_tokens": 3, "cache_read_input_tokens": 1000,
                   "cache_creation_input_tokens": 200, "output_tokens": 2},
            [{"type": "tool_use", "id": "t1", "name": "WebSearch",
              "input": {"query": "x" * 38}}]))
        + line(type="assistant", timestamp="2026-09-28T10:00:06Z", message=msg(
            "m1", {"input_tokens": 3, "cache_read_input_tokens": 1000,
                   "cache_creation_input_tokens": 200, "output_tokens": 2},
            [{"type": "tool_use", "id": "t2", "name": "WebFetch", "input": {"url": "u"}}]))
        + line(type="assistant", timestamp="2026-09-28T10:20:00Z", message=msg(
            "m2", {"input_tokens": 1, "cache_read_input_tokens": 5000,
                   "cache_creation_input_tokens": 0, "output_tokens": 300},
            [{"type": "text", "text": "the report"}], stop="end_turn"))
        + line(type="assistant", timestamp="2026-09-28T10:20:01Z",
               message={"id": "s", "model": "<synthetic>", "usage": {"output_tokens": 0},
                        "content": []}))
    return path


def test_a_claude_code_log_counts_each_response_once(tmp_path):
    [e] = read_usage("claude-code", [claude_log(tmp_path / "s.jsonl")])
    assert (e["model"], e["provider"], e["requests"]) == ("claude-example-4", "anthropic", 2)
    assert e["tokens"] == {"input": 4, "cached_input": 6000, "cache_write": 200,
                           # m2's final count; m1 had only a first count, so its
                           # output is estimated from what it wrote
                           "output": 300 + round(len(json.dumps({"query": "x" * 38})
                                                     + json.dumps({"url": "u"})) / 4),
                           "reasoning": None}
    assert e["tools"] == {"web_searches": 1, "page_fetches": 1}
    assert e["known"] == "estimated" and "1 of 2 responses" in e["note"]
    # an idle gap counts at most five minutes of work
    assert e["active_seconds"] == pytest.approx(1 + 300)
    assert "SECRET" not in json.dumps(e)
    check_usage(e)                                     # what a reader gives is recordable


def test_a_window_reads_part_of_a_session(tmp_path):
    [e] = read_usage("claude-code", [claude_log(tmp_path / "s.jsonl")],
                     since="2026-09-28T10:10:00Z")
    assert e["requests"] == 1 and e["known"] == "measured"


def test_gemini_cli_telemetry(tmp_path):
    (tmp_path / "telemetry.log").write_text(
        "{ attributes: { 'event.name': 'gemini_cli.api_response',\n"
        "  'event.timestamp': '2026-09-28T10:00:00Z', model: 'gemini-example-pro',\n"
        "  input_token_count: 12000, output_token_count: 800,\n"
        "  cached_content_token_count: 10000, thoughts_token_count: 300,\n"
        "  tool_token_count: 50 } }\n"
        + line(attributes={"event.name": "gemini_cli.api_response",
                           "event.timestamp": "2026-09-28T10:01:00Z",
                           "model": "gemini-example-pro", "input_token_count": 500,
                           "output_token_count": 100}))
    [e] = read_usage("gemini-cli", [tmp_path / "telemetry.log"])
    assert e["requests"] == 2 and e["provider"] == "google"
    # Gemini counts cached input inside its prompt count, and thoughts apart from output
    assert e["tokens"] == {"input": 2000 + 50 + 500, "cached_input": 10000,
                           "cache_write": None, "output": 800 + 300 + 100, "reasoning": 300}
    check_usage(e)


def test_saved_api_responses_from_three_providers(tmp_path):
    (tmp_path / "r.jsonl").write_text(
        line(model="claude-example-4", type="message",
             usage={"input_tokens": 10, "cache_read_input_tokens": 90,
                    "cache_creation_input_tokens": 5, "output_tokens": 20,
                    "server_tool_use": {"web_search_requests": 2}})
        + line(model="gpt-example", object="chat.completion",
               usage={"prompt_tokens": 100, "completion_tokens": 30,
                      "prompt_tokens_details": {"cached_tokens": 60},
                      "completion_tokens_details": {"reasoning_tokens": 10}})
        + line(model="gpt-example", object="response",
               usage={"input_tokens": 50, "output_tokens": 5,
                      "input_tokens_details": {"cached_tokens": 40},
                      "output_tokens_details": {"reasoning_tokens": 0}})
        + line(response={"modelVersion": "gemini-example-flash",
                         "usageMetadata": {"promptTokenCount": 70,
                                           "cachedContentTokenCount": 20,
                                           "candidatesTokenCount": 9,
                                           "thoughtsTokenCount": 4}}))
    by = {e["model"]: e for e in read_usage("api", [tmp_path / "r.jsonl"])}
    assert by["claude-example-4"]["tokens"]["cached_input"] == 90
    assert by["claude-example-4"]["tools"]["web_searches"] == 2
    assert by["gpt-example"]["requests"] == 2
    assert by["gpt-example"]["tokens"] == {"input": 40 + 10, "cached_input": 60 + 40,
                                           "cache_write": None, "output": 35,
                                           "reasoning": 10}
    assert by["gemini-example-flash"]["tokens"]["output"] == 13
    for e in by.values():
        check_usage(e)


def test_an_unknown_reader_or_a_missing_file_is_refused(tmp_path):
    with pytest.raises(WriteError, match="no reader"):
        read_usage("chat-app", [claude_log(tmp_path / "s.jsonl")])
    with pytest.raises(WriteError, match="no file"):
        read_usage("claude-code", [tmp_path / "missing.jsonl"])
