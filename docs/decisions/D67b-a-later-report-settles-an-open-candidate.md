# D67b — A later report settles an open candidate

- **Status:** Accepted — amends D45c and D59
- **Date:** 2026-11-12
- **Origin:** end-to-end sweep: four researchers settling 75 names from outside lists
- **Area:** surfaces

## Decision

When a sweep's results name a candidate already recorded under the scope:
- if it is still open and the researcher gives `member`, naming a current
  member, it is disposed `matched` to that member, on the researcher's word, as
  a new candidate would be;
- if it is already decided, it stays as it was decided.

A candidate may also carry `added_as`: the `entity_text` its documents give the
new site. Once the run's documents are staged, the candidate is disposed `added`
to the entity this run created under that name. If the run created no such
entity, the record says so in its warnings and the candidate stays open.

## Why

An outside list's names become candidates on their first sweep (D59). The
researchers who then settled them said which member each was, or documented it
as a new site. A name seen before was returned untouched (D45c, to stop
rediscovery), so every one of 75 names had to be resolved by hand with
`kg candidate resolve`, and the list's recall stayed wrong until then.

Rediscovery is still stopped: nothing new is written for a name seen before, and
a decided candidate is never re-decided. Only an open candidate is settled, and
only by the same evidence a first sighting would need: a named current member,
or a site the same run documented.
