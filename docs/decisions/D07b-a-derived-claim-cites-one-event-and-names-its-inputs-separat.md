# D7b — A derived claim cites one event and names its inputs separately

- **Status:** Accepted — amends D7
- **Date:** 2026-09-18
- **Origin:** slice 1 build
- **Area:** scoring

## Decision

The
sketch had `--from <events>`; storage gives every claim exactly one event, so
`--from` stays a single event (the derivation record) and `--inputs <claim ids>`
names the claims the value was computed from. Each input is weighed under **its
own** property, so a stale input drags the derived value down, and a rejected
input scores zero.
