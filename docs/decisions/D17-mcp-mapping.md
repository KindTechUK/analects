# D17 — MCP mapping

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** surfaces

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

The MCP mapping: `read` (brief, find, get, history, schema, deferred,
questions), `check`, `write` (event, claim, relation, entity, truth, defer,
defer_resolve, defer_drop, ask, answer, ops), `review` (list, merge, reject,
confirm_match). One core function per op; CLI and MCP are both thin wrappers.
The batched `ops` call is the main MCP write path. **MCP ops ship in the same
slice as the core op they expose**, not in a later MCP slice.
