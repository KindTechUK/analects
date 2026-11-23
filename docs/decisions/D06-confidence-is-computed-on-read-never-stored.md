# D6 — Confidence is computed on read, never stored

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** scoring

## Decision

Source-type weights in
`kg.yaml`; a value's score is `1 − ∏(1 − wᵢ)` over independent sources.
