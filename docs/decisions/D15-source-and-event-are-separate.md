# D15 — Source and event are separate

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** evidence

## Decision

A source is a document, keyed by
normalised URL, with domain, publisher, publication date, source type and a
compressed text snapshot. An event is `source + locator + quote`. The same source,
locator and near-identical quote reuses the existing event, which is how "same
value, same source → do nothing" happens automatically.
- **A quote not present in the supplied `--text` is refused** (hard rule 6).
- No text supplied → `quote_verified=false`, score ×0.7, listed in Verify.
- `--fetch` runs the same check; **off by default** in `kg.yaml`.
- Snapshots are kept, compressed, for re-verification and link rot.
