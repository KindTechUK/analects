# D6b — An unverified update is a contested value, not a separate thing

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 1 build
- **Area:** scoring

## Decision

It is
simply a disagreement that is *newer* than what is believed. The two lists are
kept disjoint so nothing renders twice, but `is_contested` is true for either.
