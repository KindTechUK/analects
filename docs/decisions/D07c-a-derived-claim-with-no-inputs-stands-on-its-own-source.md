# D7c — A derived claim with no inputs stands on its own source

- **Status:** Accepted — amends D7
- **Date:** 2026-09-18
- **Origin:** politician catch-up
- **Area:** scoring

## Decision

An `inferable`
edge resolved from a name (a donor resolved from `donor_name`) has no input
claims; it used to score zero and vanish from the other entity's page. It is now
scored by its source alone; the write path still warns that it has no inputs.
