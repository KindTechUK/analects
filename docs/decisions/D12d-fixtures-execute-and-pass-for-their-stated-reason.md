# D12d — Fixtures execute, and must pass for the reason they give

- **Status:** Accepted — amends D12
- **Date:** 2026-09-18
- **Origin:** slice 4 build
- **Area:** schema

## Decision

Every pack fixture is built and run through `kg find` by `tests/unit/test_fixtures.py`:
side `a` (and `also`) is created, side `b` is the query, and the verdict and layer
must match. A fixture must also pass for the reason its `why` states: the David
Davis / David Davies fixture passed through a constituency veto while claiming to
test the surname block, so its query no longer carries a constituency. A real-data
fixture joins them: Natalie and Charlie Elphicke, consecutive MPs for Dover.

## Why

A fixture that passes for another reason leaves the thing it names untested.
