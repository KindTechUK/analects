# D20 — `merge-entities A B` stages a same-as record; always confirmed; undoable

- **Status:** Accepted — amended by D20b and D20c
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** identity

## Decision

Afterwards A is an alias of B; conflicting values surface through the normal
contested rules. **Split is postponed**, but the re-attribution record it needs is
in the data model from the start.
