# D45b — Coverage: "the set is N" is a cited statement

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 18
- **Area:** evidence

## Decision

`kg coverage add <scope> <count> --from <event> [--qualifier "..."] [--as-of D]` stages a row in a new `coverage` table. Example: `[redacted — D65] 5 "contracted hyperscale campuses"`, citing the developer's own release. The row:

- is staged and goes through the write policy, auto under `confirm`, like a claim;
- is logged in `reviews` (D44);
- is rejected along with its event.

The sweep plan shows each merged coverage row against the scope:
- how many members it has, and how many it holds out by a rule;
- "at least N not found" when the count is higher.

Held-out members count as found, not missing: a source counts the anchor's whole set, and a scope may deliberately cover only part of it.

## Why

"We believe the set is N" was the one statement that could have shown the gap, and the graph had nowhere to put it. A count is still a claim a document makes and can get wrong; companies count "contracted campuses", not every site. So it needs a source, a quote and a qualifier, never a number typed in.

## Consequences

A qualifier is matched by reading it, not by the engine: "5 contracted hyperscale campuses" against 16 members of every kind is a comparison for a person to judge. The plan shows the numbers side by side and does not claim they measure the same thing.
