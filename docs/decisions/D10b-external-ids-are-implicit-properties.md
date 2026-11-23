# D10b — External ids are implicit properties

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** schema

## Decision

A pack declares ids under
`identity.external_ids`; the loader gives each one an implicit `string` property,
so an id is stored as an evidenced claim like every other value. A pack may
declare the property itself (to add a description or mark it required) and that
declaration wins.

## Why

The alternative was declaring every id twice, and the
resolver's layer 1 would then have to read from somewhere other than claims.
