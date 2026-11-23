# D18 — Two timelines

- **Status:** Accepted — clarified by D18d (staleness counts from the source date) — amended by D52 (a partial date compares as the span it names; a value can end)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

Valid time (`valid_from`/`valid_to`/`period`) and record
time (`recorded_at` from the source's publication date, `merged_at`).
`--as-of D` = what was true then; `--known-at D` = what we believed then.
`max_age` and fading count from `recorded_at`. Dates carry precision
(`2025`, `2025-Q3`, `2025-06`, `2025-06-14`, `2026-H2`) and compare as ranges.
