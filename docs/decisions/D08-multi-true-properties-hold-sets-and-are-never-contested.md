# D8 — `multi: true` properties hold sets and are never contested

- **Status:** Accepted — amended by D8b (sets drop ended members)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** scoring

## Decision

Membership is
removed by an evidenced `--retract`, which also works on single-valued properties
("the source withdrew this"). Aliases only feed the resolver at score ≥ 0.3.
