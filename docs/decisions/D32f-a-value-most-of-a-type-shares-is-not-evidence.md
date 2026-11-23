# D32f — A value most of a type shares is not evidence that two records match

- **Status:** Accepted — amends D11b
- **Date:** 2026-09-21
- **Origin:** checkpoint — first real sessions
- **Area:** identity

## Decision

Context agreement ignores any `(field, value)` held by more than
`resolver.common_value_share` of that type's entities (default 0.5). The share is
measured over the candidate pool the resolver already loads, and only where there
are at least ten entities of the type — below that it is not a measurement, so
every agreement counts as before.

## Why

D11b promotes a near-miss name to a proposal when two or more context fields
agree. On a graph of seventy US data centers, `country=US` agrees for sixty-eight
of them and `owner=CoreWeave` for the eight CoreWeave sites — so every pair of
CoreWeave sites "agreed on two fields" and every pair of CoreWeave sites was
proposed as a duplicate. `kg dupes` returned a screen of sites in six different
states proposed as each other, and the importer parked sixteen questions of which
ten were this.

Agreement is only evidence when it is surprising. Sharing a value that most of
the type shares is not surprising; it is the background. After the change,
`dupes` on the same graph returns nothing, the same import creates eighty sites
instead of seventy, and the six questions it still asks are all real ones —
Colossus 1 against Colossus 2, QTS Richmond 1/2/3.

The measurement guard matters: a two-entity test fixture would otherwise find
*every* shared value "common" and stop proposing anything at all.
