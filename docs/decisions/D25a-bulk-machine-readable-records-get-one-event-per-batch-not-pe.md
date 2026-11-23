# D25a — Bulk machine-readable records get one event per batch, not per row

- **Status:** Accepted — clarified by D31c (a batch is a record: a CSV row, an API object) and by D35c (a member's line in a division list is itself a record)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** evidence

## Decision

One division import = one `official_record` event cited by all 650 `cast` claims.
Votes and interests are imported per person or per topic, never wholesale.
