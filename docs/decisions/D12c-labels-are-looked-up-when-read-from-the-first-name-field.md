# D12c — Labels are looked up when read, from the first name field

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** politician catch-up
- **Area:** schema

## Decision

A person
was being labelled by their peerage alias: labels were frozen into the relation
when written, and `name` and `aliases` tied on one-second timestamps. Labels are
now resolved on read, trying name fields in the pack's order, and timestamps are
stored to the microsecond.
