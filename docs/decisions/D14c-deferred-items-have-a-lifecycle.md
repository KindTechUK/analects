# D14c — Deferred items have a lifecycle

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** reading

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

Deferred items have a lifecycle: `defer` → `defer resolve --into <id>`
or `defer drop --why`. Items with no entity appear in `kg brief --deferred` and in
`find` results when the text matches, so a company-level commitment resurfaces
when you research that company's sites.
