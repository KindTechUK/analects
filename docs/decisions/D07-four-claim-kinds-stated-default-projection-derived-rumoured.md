# D7 — Four claim kinds: `stated` (default), `projection`, `derived`, `rumoured`

- **Status:** Accepted — amended by D7b (inputs are claims), D7c (no inputs) and D7d (a derivation from its own source)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** scoring

## Decision

No `estimate` kind — guesses go to `defer`.
- `projection` never contests `stated`; it goes stale once its date passes with no
  `stated` claim (this generalises the pack's `first_delivery` rule).
- `derived` needs `--method` and inputs; scored at source weight × lowest input score.
- `rumoured` (anonymous or "reportedly" sourcing) is weighted ×0.5 and **never**
  promotes to current on its own, however often it is repeated.
