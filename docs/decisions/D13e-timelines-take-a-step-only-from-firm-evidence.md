# D13e — Timelines take a step only from firm evidence

- **Status:** Accepted — amends D13; extended by D49d (status as dated milestones)
- **Date:** 2026-09-18
- **Origin:** slice 3 golden session
- **Area:** schema

## Decision

The status timeline, and the backward-step and terminal-exit checks built on it,
use only claims that could stand alone — whose own weight clears the supersede
threshold. The entity timeline (`--full`) lists every event and every start and
end of a state, including incoming relations, but labels a weaker claim
`(unverified — <domain>)` instead of presenting it as history. A value that ends
and restarts on the same day (re-elected for the same seat) is continuity and is
not listed.

## Why

The first slice-3 golden showed a lone blog post, which the engine had correctly
refused to believe, appearing in the status timeline as the latest step. Because
the backward-step check reads that timeline, a single weak source could also have
invented a "stepped back" finding.
