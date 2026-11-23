# D26f — Golden sessions pin the clock, not just the read date

- **Status:** Accepted — amends D26d; amended by D26g
- **Date:** 2026-09-18
- **Origin:** slice 3 golden session
- **Area:** build

## Decision

`KG_NOW` pins the wall clock used for `created_at` and `merged_at`. Each call
returns the pinned instant plus one more microsecond, so rows still sort in the
order they were written. The golden runner sets it from the session's `today`.

## Why

D26d pinned the date a session is READ on, but a compiled truth shows the date it
MERGED, which came from the real clock — the slice-3 snapshot would have changed
every day.
