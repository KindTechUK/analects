# D40e — The register is imported first

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 13 build
- **Area:** findings

## Decision

Where several sources name the same organisations, the authoritative register
goes in first — Companies House before the connection queue, before a register of
interests, before anything that names a company in passing. `SKILL.md` says so,
and the slice-13 golden imports in that order deliberately.

This is guidance, not a rule the engine enforces. Any order produces a correct
graph.

## Why

Found in slice 11 and left open. Import order changes how much a person is asked.
With the company register first, every later customer or donor name resolves
against a company that already has its number, its incorporation date and its
previous names, and resolution is silent. With the queue first, the register's
fuller names ("APATURA BATTERY - PROJECT HOLDING 1 LIMITED") arrive later as
close calls against the shorter names already held, and each one is a question
for a human.

Both behaviours are correct — the resolver is doing its job in both — but one
costs an afternoon of confirmations and the other costs none. Nothing in the tool
said which way round to do it, so the tool now does.
