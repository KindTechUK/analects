# D36b — Two names numbered differently are two things

- **Status:** Accepted — extends D11b
- **Date:** 2026-09-22
- **Origin:** slice 9 build; first seen in slice 5
- **Area:** identity

## Decision

The resolver vetoes a pair whose names both carry a **bare number** and whose
numbers do not overlap. Only bare numbers count: a token that is nothing but
digits. A number with a unit welded to it — `200MW`, `275kV` — is a measurement
and is ignored.

## Why

Found twice on real data, in both packs, as the same failure:

- Slice 5, Epoch: `Colossus 1` was proposed as `Colossus 2`. The import stopped
  to ask, and took **thirteen** of Colossus 1's timeline observations down with
  it, since a record whose subject is deferred cannot be written.
- Slice 9, NESO: `Apatura Project 21 Ltd`, `22`, `23` and `35` were each proposed
  as `Apatura Project 29 Ltd`. Four separate companies, one character apart, and
  four questions a person had to answer by hand before anything could land.

These are not close calls. A number in a name is there to distinguish the thing
it names from its siblings, and two siblings are never one entity. Every
counter-example we could think of argues the same way: Terminal 4 is not
Terminal 5, and the pack already says a campus's phases are period claims rather
than separate entities, so `Phase 1` and `Phase 2` do not arise.

The unit guard is what makes the rule safe, and it is not hypothetical. Queue
entries are named after their capacity — `Auldhouse 200MW BESS` — and capacities
get revised. Vetoing on `200` against `250` would split one project into two the
first time it grew, which is precisely the harm the rule exists to prevent,
inflicted in the other direction.

The effect is only ever to **keep things apart**: a veto can never create a
match. The cost of being wrong is therefore a duplicate a person can merge,
never a silent merge of two things that differ.

Recovering the thirteen Colossus timeline rows changed the slice-5 golden from
`created 6, deferred 1, skipped 13` to `created 7, updated 52`.
