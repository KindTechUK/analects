# D31i — A name is only split where the source's own convention says how

- **Status:** Accepted — extended by D35 (storing a split is not comparing with one)
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** schema

## Decision

The Parliament importer derives `surname` and `given_name` from `nameListAs`
only for Commons members, where that field means "surname, forename". For the
Lords it derives neither, and a single initial is never stored as a given name.
A required property we cannot fill is left empty and warned about.

## Why

`"Cameron of Chipping Norton, L."` read under the Commons convention gives the
surname "Cameron of Chipping Norton" and the given name "L." — one a title, the
other an initial, both wrong, and both then used by the resolver to decide who
is who.

An empty required field is visible and says "we do not know this". A wrong one
looks like knowledge. The pack's warning is the honest outcome.
