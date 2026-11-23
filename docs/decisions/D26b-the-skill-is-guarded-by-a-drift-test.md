# D26b — The skill is guarded by a drift test

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** build

## Decision

`tests/unit/test_skill_drift.py`
compares `SKILL.md`'s "Available now" block with `kg help --agent` in both
directions: nothing documented may be missing, and nothing built may be
undocumented. The skill also carries its slice number, and unbuilt commands are
listed with the slice that adds them.
