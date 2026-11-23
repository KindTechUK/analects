# D18d — Staleness counts from when we learned a fact, not when it became true

- **Status:** Accepted — clarified by D33f (how it is worded) — clarifies D18
- **Date:** 2026-09-18
- **Origin:** real-MP run
- **Area:** time

## Decision

D18 already said `max_age` counts from the source's date; the renderer was using
`valid_from`, so a party joined in 2001, in a record fetched that day, showed as
9,234 days stale.
