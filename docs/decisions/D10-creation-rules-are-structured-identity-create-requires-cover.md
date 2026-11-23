# D10 — Creation rules are structured (`identity.create_requires`), covering both properties and edges

- **Status:** Accepted — softened by D13b; creation check as built in D13g; the promised name derivation delivered by D35 (for comparison only)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** schema

## Decision

`required: true` applies at creation only.
`person.surname`/`given_name` are derived from `name` when absent.
