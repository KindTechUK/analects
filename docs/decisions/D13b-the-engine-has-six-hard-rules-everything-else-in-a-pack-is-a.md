# D13b — The engine has six hard rules; everything else in a pack is an optional hint that warns rather than refuses

- **Status:** Accepted — amended by D33b (completeness hints are read at review) — amends D10 and D13; rule 5 amended by D13g
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

This was a correction made mid-interview:
the first draft was over-constrained and would not have generalised to a new
domain. Hard rules: evidence on every claim; append-only; stage before merge;
fuzzy/merge/split always confirmed; `find` must run before entity creation; a
quote absent from supplied text is refused. Hints (`create_requires`,
`discriminators`, `blocking`, `status_machine`, `stale_rules`, `required`,
`inverse_of`) all degrade gracefully: a new pack can be entity names, property
types and ids alone and still work.
