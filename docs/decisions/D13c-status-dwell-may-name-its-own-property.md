# D13c — `status_dwell` may name its own property

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** schema

## Decision

The rule takes `property:`,
falling back to `status_machine.property`.

## Why

The politician pack tracks how
long someone has been a `candidate` without declaring a full state machine, and
requiring a machine for a dwell rule would have been a hint demanding a hint.
