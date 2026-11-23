# D6d — `current` is ranked by RECORD time, not valid time

- **Status:** Accepted — amends D6a (ranking uses record time)
- **Date:** 2026-09-18
- **Origin:** slice 2 build
- **Area:** scoring

## Decision

An 8-K published in
March describing a handover effective 1 January is better information about today
than a filing from 10 January, even though its `valid_from` is earlier. Candidates
are therefore sorted by `recorded_at` (when we learned it), with `valid_from` as
the tie-break, and a value whose `valid_to` has passed is not in the running at
all. Ranking by valid time alone — the slice 1 behaviour — got operator handovers
exactly backwards.
