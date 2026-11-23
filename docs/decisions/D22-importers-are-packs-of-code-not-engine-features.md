# D22 — Importers are packs of code, not engine features

- **Status:** Accepted — extended by D31g (what an importer defers), D31 (batches are atomic) and D33e (what it reports instead of asking)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** build

## Decision

`kg import <name>`
produces an `ops` batch; each row becomes an event with `source_type=aggregator`
or `official_record` and the row as its quote. Import changesets may `auto`-merge,
but proposed duplicates still wait. First importer: Epoch (~50 US sites, small on
purpose while thresholds are tuned). Placed after the resolver slice so imports
cannot bake in duplicates, and before the first real research session so that
session runs against a filled graph.
