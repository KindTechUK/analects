# D6c — A value never silently disappears

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 1 build
- **Area:** scoring

## Decision

Found in a live run: when no value
clears the supersede threshold, the engine shows the least-bad one flagged
`[unverified]` **and** keeps every other candidate visible. Dropping a value an
analyst has seen in the wild is worse than showing a weak one.
