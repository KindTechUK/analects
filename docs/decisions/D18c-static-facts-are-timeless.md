# D18c — Static facts are timeless

- **Status:** Accepted — amends D18b
- **Date:** 2026-09-18
- **Origin:** real-MP run
- **Area:** time

## Decision

A name, a member id or a surname has no
time dimension, so `--as-of` does not filter it. D18b (an undated claim is valid
only from when it was recorded) was being applied to them, so a view of David
Cameron as of 2012 showed an id instead of a name. D18b now applies only to
`valid_range` and `period` properties; static properties and static edges are
always included.
