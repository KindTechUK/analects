# D16 — `kg check` takes structured mentions from the agent, and is otherwise deterministic

- **Status:** Accepted — completed by D34 (the verdicts, and the order they run in); amended by D56 (`--report` checks a research run's report, still without a model)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** surfaces

## Decision

The agent has already read the document; the CLI does quote
checking, resolution, diffing, triage into `stale`/`missing`/`unmatchable`, and
`ops` with `$ref`. Built-in extraction (`--extract`, an API call) comes later, for
unattended runs only.

## Why

No API key, no cost, no randomness inside the engine;
fully testable with fixed mention files; identical from Claude Code and claude.ai.
