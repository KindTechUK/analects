# D29b — Real people, only through real sources

- **Status:** Accepted — supersedes D29
- **Date:** 2026-09-18
- **Origin:** real-MP run
- **Area:** build

## Decision

Golden sessions may
use real, named people, but every fact about them must come from a captured real
source (`tests/golden/sources/`, stored byte for byte with its URL and licence)
and every quote must appear verbatim in it — the quote check (hard rule 6)
enforces this mechanically, and the `politics_real_members` session asserts that
an invented fact about a real person is refused. Invented facts and quotes stay
confined to fictional people (`politics_s2_member`), which remains useful for
scenarios real data rarely supplies: rumours, whip suspensions, disputed sources.
Real data comes from the UK Parliament Members and Commons Votes APIs (Open
Parliament Licence v3.0).

Real data found three bugs the fictional member did not:
