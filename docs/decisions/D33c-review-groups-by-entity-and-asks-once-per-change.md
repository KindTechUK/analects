# D33c — Review groups by entity, counts evidence, and asks once per change

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 6 build
- **Area:** reading

## Decision

`kg review` is organised around entities, not around rows:

- rows are grouped under the entity they concern;
- each claim is shown against the value we already hold —
  `it_power_mw: 200 MW → 260 MW`, or "(corroborates)" when it agrees;
- **a new entity's own fields are the entity**, so they appear on its line and
  not again beneath it;
- **evidence is counted, not listed**: twelve rows of one CSV is one fact about
  where this came from, and only an event that is itself waiting gets a line;
- **two sources proposing the same change are one question**, annotated with how
  many say so;
- a new entity that looks like one we already hold is flagged, because creation
  ran the resolver before the rest of the changeset existed (D31g);
- `--diff` reads merged rows instead of staged ones: the same view, answering
  "what did this session change".

## Why

The first draft listed every staged row. A three-site import produced 157 lines,
and the thing a person was actually being asked about was somewhere inside them.
Every rule above deletes a kind of line that carried no decision.
