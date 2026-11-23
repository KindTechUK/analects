# D46b — The brief is the prompt, generated

- **Status:** Accepted — amended by D55 (without `--channel`, one prompt for a research run over the scope; nothing local in any brief)
- **Date:** 2026-09-22
- **Origin:** slice 19
- **Area:** surfaces

## Decision

`kg sweep brief <scope> [--channel C | --due] [--out DIR] [--json]` (MCP: `read op=sweep_brief`) emits, per channel, exactly what a researcher needs:

- who belongs: the scope's criteria and its named exclusions;
- the channel: its `how`, `playbook`, `traps`, `evidence`, what it applies to, and when it was last checked ("report only what is new since then");
- the members, with the values that place them (locality, county, region, country), so nothing already held is reported as new;
- candidates already decided, and those still open;
- coverage, if a source has said how many there should be;
- the evidence rules;
- the exact results JSON to hand back, and a short "do not" list.

`--due --out DIR` writes one brief per due channel.

## Why

Two sweeps took six hand-written prompts. Writing them by hand is not just work; it is where the knowledge leaks out of the project, and it is unreproducible — the second researcher on the same channel gets whatever the orchestrator remembers that day.

Generating the brief makes a sweep mechanical: plan, briefs, one researcher per brief, record. It is also what makes the runner interchangeable (D45d): the same text serves a Claude Code subagent today and a hosted research session later, because it is data, not a message in someone's prompt.

## Consequences

The brief is long. It is not for a person to read end to end; `kg sweep plan` remains the human view.
