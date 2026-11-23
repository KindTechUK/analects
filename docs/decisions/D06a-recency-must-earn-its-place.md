# D6a — Recency must earn its place

- **Status:** Accepted — amended by D6e (the fading rule is retired)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** scoring

## Decision

A newer value replaces the current one only
if its score ≥ `supersede_threshold` (0.6) **or** it has ≥ 2 independent sources.
Otherwise it is an **unverified update**: kept, shown in the brief's **Verify**
section, not promoted.

Supporting rules:
- **Domain trust** map in `kg.yaml` overrides the source-type weight per publisher.
  Starts empty; `reporting` lowered to 0.45.
- ~~**Fading:** past `max_age`, weight halves over one further `max_age` period,
  counted from the source's publication date (D18).~~ **Retired by D6e:** age is
  now a staleness flag, not a reduction in confidence.
- **Echo detection:** sources count as independent only if domains differ *and*
  quotes are not near-duplicates (similarity > 0.9 counts as one source).
- Weak claims are still stored, and still corroborate.

## Why

A large share of current news is AI-generated;
pure recency would let one such article silently flip a status.
