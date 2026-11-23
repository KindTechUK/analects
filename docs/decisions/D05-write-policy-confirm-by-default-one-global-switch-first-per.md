# D5 — Write policy: `confirm` by default; one global switch first, per-operation rules later

- **Status:** Accepted — completed by D33 (per-operation rules and escalations)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** writes

## Decision

Under `auto`, writes are still staged and then merged, so the audit
path is identical. Two things no setting can override: **fuzzy-match confirmation**
and **entity merges** (extended in D20 to splits).
