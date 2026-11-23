# D32c — Thin sourcing is one fact about an entity, not one per property

- **Status:** Accepted — amends D14
- **Date:** 2026-09-21
- **Origin:** checkpoint — first real sessions
- **Area:** reading

## Decision

When three or more of an entity's properties have a current value that nothing
supports well, the brief says so once, naming the count, the domains and the
properties, instead of emitting one Verify line per property. Below three, each
is listed as before.

## Why

After a bulk import every property of every entity rests on one aggregator. A
freshly imported site produced thirteen Verify lines, of which the first five
shown were `name`, `country`, `region`, `locality` and `buildings` — and the only
two that mattered, a contested grid capacity and a contested developer, were
behind "+8 more".

Verify is meant to be the first thing read in a session. A list that puts
"verify that this site is in the United States" above a genuine disagreement is
worse than no list. Collapsing it moved the two real items to the top.
