# D14 — Brief layout

- **Status:** Accepted — amended by D14d, D14e and D14f
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** reading

## Decision

*Text restored: the opening words were lost when the RFC was split into ADRs (D30).*

The brief is laid out as: header → compiled truth (labelled inference, dated) →
**Verify** → Contested → Stale → Rumours → Deferred → Open questions → Pending
(staged, unmerged). `--full` adds all current values, edges and the status timeline.
Compact brief is capped at ~400 tokens per entity, set briefs at ~60.
