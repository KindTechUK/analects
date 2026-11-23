# D9 — Edges are stored once, in a canonical direction; the mirror name is an alias declared with `inverse_of`

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

The loader rejects an undeclared mirrored pair.
Canonical side = the entity that is "about" the other: `permit.for`,
`interconnection_request.for`, `power_supply.supplies`, `financing.funds`,
`interest.declared_by`, `statement.made_by`.
