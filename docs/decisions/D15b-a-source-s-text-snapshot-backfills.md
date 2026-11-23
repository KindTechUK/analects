# D15b — A source's text snapshot backfills

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** evidence

## Decision

If the first event for a document
arrives without text and a later one supplies it, the snapshot is filled in then.
The earlier event keeps `quote_verified=false`; re-verification against the new
snapshot is a slice 1 concern.
