# D33e — An import merges itself, and reports what a stricter policy would have asked

- **Status:** Accepted — extends D22
- **Date:** 2026-09-21
- **Origin:** slice 6 build
- **Area:** build

## Decision

`kg import` merges its own changeset regardless of `write_policy`, as D22 says it
may. Before merging it computes the verdicts anyway and reports them as counts:
*"merged without review (an import is one decision). Your policy would otherwise
have asked about: 19 × your policy confirms every entity."*

## Why

A person who runs an import has already made the decision the policy exists to
ask about — once, for the whole dataset. Asking again per row is the attrition
D33 is trying to avoid.

But the information is still worth having, and it is free: the same verdicts that
would have held the rows can be counted instead. This is also where pack
completeness surfaces for an import, now that it is checked at review (D33b).
