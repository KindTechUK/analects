# D12 — Fixtures are partial records, not name strings

- **Status:** Accepted — amended by D12d
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

Fixtures are partial records, not name strings, optionally asserting the
layer, with `also:` for extra entities. Run by pytest and by `kg schema test`.
The loader rejects unknown fixture fields.
