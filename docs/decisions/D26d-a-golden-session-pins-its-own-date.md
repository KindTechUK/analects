# D26d — A golden session pins its own date

- **Status:** Accepted — amended by D26f (the clock is pinned too)
- **Date:** 2026-09-18
- **Origin:** slice 1 build
- **Area:** build

## Decision

Scores fade with age, so a
snapshot taken today would differ tomorrow. Sessions carry `"today"`, and the
renderer takes that date rather than calling `date.today()` itself.
