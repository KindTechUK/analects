# D34d — A dated mention is checked against its own date

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 7 build
- **Area:** time

## Decision

Where a mention carries `valid_from` (or `on`), `check` compares it against the
graph **as of that date**, not as of today, and says which date it used.

## Why

Natalie Elphicke's party in May 2024 came back as `missing` — "we hold no party
for this entity" — because she left Parliament in 2024 and nothing is current
now. The graph holds her party for that date perfectly well; the question was
being asked about the wrong day.

A mention with a date is a statement about that date. Checking it against today
turns every historical fact into a gap, and would have had an agent re-adding
facts the graph already had.
