# D9c — Incoming relations group by the other entity

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 2 build
- **Area:** schema

## Decision

Read from the object's
side, the stored value is the object itself, so grouping by value would collapse
every site operated by one company into a single row. The rows are flipped to
point at the subject before grouping, which also gives each one the subject's own
label.
