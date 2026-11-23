# D23b — Wide mode as built

- **Status:** Accepted — amended by D32d (what is true of the set is not a ranking) — implements D23
- **Date:** 2026-09-18
- **Origin:** slice 3 build
- **Area:** reading

## Decision

- `kg query --type T --where …` matches CURRENT values, including relation labels
  (`operator=Crusoe`), with `=`, `!=`, `>`, `>=`, `<`, `<=`, `~` (contains) and
  `field in [a, b]`. Comparison is numeric when both sides are numbers, otherwise
  case-insensitive text; ISO dates compare as text. A lapsed value matches nothing.
- A watchlist stores a query (re-run every time, so new entities join), fixed ids,
  or both, plus the props a sweep is about. Watchlists are not graph data: they are
  not staged and can be edited or removed.
- `kg brief --set` prints one line per entity and a worklist ranked by attention —
  3 × verify + 2 × contested + 2 × stale + questions + deferred — with ties going to
  the least recently confirmed entity, the one most likely to have moved on.

## Why

A sweep has to decide where to look first; unverified and contested values are
where a session's work changes what is believed.
