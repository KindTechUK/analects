# D21 — Duplicates are hunted, not just fixed when noticed

- **Status:** Accepted — implemented by D21b
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** identity

## Decision

`kg dupes` runs the
fuzzy layer pairwise within blocks and stages proposed merges; it runs
automatically on `merge` for newly merged entities; a shared external id is a hard
duplicate signal shown in Verify; and `kg not-same A B --why` stores a permanent
different-from decision so the same false pair is never proposed twice.
