# D18b — An undated claim says nothing about the past

- **Status:** Accepted — amended by D18c (static facts are excluded)
- **Date:** 2026-09-18
- **Origin:** slice 2 build
- **Area:** time

## Decision

A January 2026 filing
saying "Crusoe operates the site" is not evidence about June 2025, so `--as-of
2025-06-01` must not answer with it. An undated claim is valid from its
`recorded_at` onwards, and an as-of question before that returns nothing, stated
plainly ("nothing was true of this entity on …"). "Required but missing" warnings
are suppressed for point-in-time reads: they are about the graph's completeness,
not about that date.
