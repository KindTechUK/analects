# D9b — An edge is a claim whose value is an entity

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

It inherits valid ranges,
contested handling, `rumoured`, `--retract`, scoring and `history` for free. Edge
`attributes` (e.g. `cast.decision`) are fields on that claim. `evidence_policy:
inferable` means the claim may be `derived` instead of quoted.
