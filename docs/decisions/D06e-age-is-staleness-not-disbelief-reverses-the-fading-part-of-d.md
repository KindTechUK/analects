# D6e — Age is staleness, not disbelief. (Reverses the fading part of D6a.)

- **Status:** Accepted — amends D6a
- **Date:** 2026-09-18
- **Origin:** politician catch-up
- **Area:** scoring

## Decision

Slice 1 halved a claim's weight for every `max_age` period past its limit, so an
old filing could not block an update for ever. But the supersede rule already
lets any well-supported update through regardless of the incumbent's age, so
fading only ever helped *weakly* supported updates win — the thing D6a exists
to prevent — and it made a 2019 official record that someone sits in Parliament
read as 2% believed. Confidence is now unfaded; age is shown as a `[stale]` flag
(and, from slice 3, the brief's Stale section), and a weak newer value appears as
an unverified update to check rather than winning by default. `fade_halflife_multiple`
is gone from `kg.yaml`.
