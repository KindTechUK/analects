# D32e — Identical forecasts print once

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** checkpoint — first real sessions
- **Area:** reading

## Decision

Where several projections of one property render the same value, `kg get` prints
one line.

## Why

A dated timeline that forecasts "operational" at three future dates is three
claims and one statement. Three identical `> expected: operational` lines is
noise that hides the projections which do differ.

The claims themselves are kept apart, as D6g requires — this is only what is
shown.
