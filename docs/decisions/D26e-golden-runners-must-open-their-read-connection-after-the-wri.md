# D26e — Golden runners must open their read connection after the writes

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 1 build
- **Area:** build

## Decision

A
SQLite connection opened earlier can serve a stale snapshot; that made the slice 0
session flaky, passing alone and failing in the full suite.
