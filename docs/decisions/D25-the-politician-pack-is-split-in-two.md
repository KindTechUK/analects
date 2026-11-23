# D25 — The politician pack is split in two

- **Status:** Superseded in part by D25b (politicians now run through every slice); Popolo stays parked
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** build

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

The politician pack is split in two. It is loaded and fixture-tested in the
resolver slice as an early, cheap check that the format generalises; used for real
(importers, an MP session) in a late slice. **Popolo export is parked** — it is a
one-way bulk enrichment nothing in the loop depends on.
