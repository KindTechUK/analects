# D12b — Entities are named by their pack's `name_fields`

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 2 build
- **Area:** schema

## Decision

A permit is named by
`title`, an interconnection request by `project_name`. Lookup and relation labels
both went through a hardcoded `name`, so `kg get "Air permit 2026-114"` failed
and relations showed ids. Found in the end-to-end sweep, not by the tests.
