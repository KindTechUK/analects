# D23 — Both research modes are first-class: deep (one entity) and wide (a field or set)

- **Status:** Accepted — implemented by D23b
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** reading

## Decision

Wide mode adds `kg query --type T --where …` over current values,
database-stored watchlists, `brief --set` with a table plus a **worklist** ranked
by attention needed (stale count, Verify items, oldest `recorded_at`, open
questions), and `--props` to narrow a sweep to the properties it is about.
Batched `ops` already span many entities; `review` groups by entity.
