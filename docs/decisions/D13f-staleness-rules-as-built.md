# D13f — Staleness rules as built

- **Status:** Accepted — implements D13; extended by D48 (expectations, and freshness by status)
- **Date:** 2026-09-18
- **Origin:** slice 3 build
- **Area:** schema

## Decision

- **max_age** (always on): the current value was last confirmed longer ago than the
  property allows, counted from the source date (D18d).
- **projection_passed** (built in for every date projection, per D7): a projected
  date has passed and nothing has confirmed the property. A partial date passes
  when the period it names ENDS — `2026-H1` passes after 30 June. A pack rule with
  `while_status` restricts it to those statuses, so a delivery date that passed
  after the site went operational is not stale.
- **status_dwell** (pack-configured): the current status began more than `days`
  ago.

Stale is a flag for re-checking, never a reduction in confidence (D6e).

## Why

These are the three rules the packs actually need, and none needs an expression
language.
