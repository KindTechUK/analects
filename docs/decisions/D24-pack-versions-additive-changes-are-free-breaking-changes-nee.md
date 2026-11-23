# D24 — Pack versions: additive changes are free; breaking changes need a read-time migration

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** writes

## Decision

Claims record the pack version they were written under.
`kg schema upgrade` refuses a breaking change with no `migrations:` block and
lists what would be orphaned. Removed properties stay readable, marked `retired`.
While packs are `0.x`, `--reset-dev` may wipe and re-import instead.
