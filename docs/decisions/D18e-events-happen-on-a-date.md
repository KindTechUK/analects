# D18e — Events happen on a date: `temporal: event`

- **Status:** Accepted — extends D18
- **Date:** 2026-09-18
- **Origin:** real-MP run; built in slice 3
- **Area:** time

## Decision

A fourth temporal kind, `event`, for properties and edges that record something
that HAPPENED on a date — a vote cast, a statement made, an interest declared.

- Written with `--on DATE` (stored as the claim's `valid_from`, with no end). An
  event refuses a valid range; a static fact refuses every date; state refuses
  `--on`. An event written without `--on` is dated by its source and warns.
- Never current and never expired: events are part of the record, newest first.
- In an as-of view, an event appears only on or after its date.
- Two events with the same value on different dates are two events. Two
  conflicting accounts of ONE event (same target, same date — a member recorded
  as voting aye and no in one division) are contested.
- The politician pack declares `cast`, `made_by` and `declared_by` as events.

## Why

Real MPs showed the engine knew only state (a party holds over an interval) and
timeless facts (a name). As a static edge, a vote cast in May 2024 appeared in an
as-of-2023 view. The new warning then caught the real-data golden itself: its
vote had no `--on`, so it was dated by the day the source was fetched.
