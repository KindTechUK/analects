# D44b — `kg trace` is the audit view

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 17a
- **Area:** reading

## Decision

`kg trace <entity> [--property P] [--json]` (MCP: `read op=trace`) shows every claim about an entity, **rejected and retracted ones included**, grouped by property. For each claim it shows:

- value and kind;
- the source URL and source type, the published date, the locator and the verbatim quote;
- whether the quote was checked, and the SHA of the capture it was checked against (D41);
- when it was staged;
- every decision about it (D44): who (declared), through what, how it was chosen, and why.

It also shows:

- the entity's own creation event and decision;
- edges pointing at the entity;
- truths, questions and deferred items, with their closures;
- entity-merge decisions.

## Why

`kg history` answers "what has been claimed for this property", and hides rejected rows. `kg audit` answers "can the archive still produce every quote". An audit of one entity needs both, plus the decisions. Before this, assembling one meant running `kg history` once per property and querying SQLite by hand.

Rejected rows are part of the answer: a figure that was proposed, found wrong and refused, with the reason, is exactly what an auditor asks about.

## Consequences

The trace is long by design. It is a record, not a brief. `--property` narrows it, and the brief (D14) remains the thing to read first.
