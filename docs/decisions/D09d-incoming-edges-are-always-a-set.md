# D9d — Incoming edges are always a set

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 2 build
- **Area:** schema

## Decision

A site has one operator; an operator
has many sites. Cardinality is a property of the direction you read from, so the
pack's `multi` applies outgoing and incoming is always a set.
