# D14b — Compiled truth is versioned, staged like any other write

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** reading

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

Compiled truth is versioned, staged like any other write, never used as
evidence, ignored by `check`. The brief warns when newer merged claims exist than
the truth text.
