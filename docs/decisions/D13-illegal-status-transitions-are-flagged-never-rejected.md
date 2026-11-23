# D13 — Illegal status transitions are flagged, never rejected

- **Status:** Accepted — amended by D13b, D13d and D13e
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

Forward skips are
normal (we often never see "permitted"). Backward steps and exits from a terminal
state go to **Verify**. Stage order comes from the order of the `values:` list.
Staleness uses three built-in rules only — `max_age`, `projection_passed`,
`status_dwell` — which the pack selects and configures. No expression language
until a real case needs one.
