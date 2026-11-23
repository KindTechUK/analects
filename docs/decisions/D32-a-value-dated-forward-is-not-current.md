# D32 — A value whose validity has not begun is not current

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** checkpoint — first real sessions
- **Area:** time

## Decision

`ScoredValue.not_yet(on)` mirrors `expired(on)`: true when every claim behind a
value has a `valid_from` after the date being read. A value that has not started
is excluded from `current` and from set membership, exactly as an expired one is.
Asked `--as-of 2028`, a value valid from 2027 is current again.

## Why

The engine had only half the test. `expired` dropped values whose validity had
ended; nothing dropped values whose validity had not begun, so a claim dated
forward was current today.

A wide sweep found it: a site with nothing built read `status: operational`,
because Epoch's forecast said two buildings would be operational in November
2027 and the derived status inherited that date. The numeric values on the same
rows were right, but only because they were `projection` kind — the engine was
relying on the claim's kind to keep the future out, which works only for as long
as every forward-dated claim remembers to be a projection. One did not.

265 unit tests and eight golden sessions did not catch this. A sweep over a set
of real sites did, on the first try.
