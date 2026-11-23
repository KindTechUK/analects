# D30 — Decisions are ADRs; DESIGN.md is the current design

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** user request during slice 3
- **Area:** build

## Decision

`docs/DECISIONS.md` — one long RFC with addenda appended per slice — is replaced by:

- **`docs/adr/`**, one Architecture Decision Record per decision, keeping the
  existing IDs (D6a, D18c, …) because code, tests and commits cite them. An
  accepted ADR is never rewritten: a change is a new ADR, and the old one is
  marked `Superseded by` / `Amended by`, with any retired passage struck through
  and pointed at its replacement. The index (`adr/README.md`) is generated from
  the files by `scripts/adr_index.py`.
- **`docs/DESIGN.md`**, which states only what is true now and links the ADRs
  behind each part. It is corrected in the same commit as any change to the
  design.
- Backlog ("carried into slice N") lives in `PLAN.md`, not among decisions.
- `tests/unit/test_docs.py` fails on a dead ADR link, an ADR without a status, a
  status naming a successor that does not exist, or an ADR missing from the index.

The two entries previously marked "(revised)" became their own records: D25 is
superseded in part by D25b, and D29 by D29b.

## Why

Decisions were being reversed as the slices met real data — fading (D6a → D6e),
fictional-only test people (D29 → D29b), postponing politicians (D25 → D25b) — and
the only way to know what was true was to read the addenda to the end. ADRs make
supersession explicit, the same way the graph itself never edits a claim but
supersedes it.
