# D7d — A derivation is not charged for its own source twice

- **Status:** Accepted — amends D7
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** scoring

## Decision

D7 scores a derived claim at `source weight × lowest input score`. That stands
where the derivation comes from somewhere other than its inputs. Where every
input cites the derivation's own event, the score is the lowest input score
alone: the source weight is already inside it.

## Why

Epoch says a site has two buildings operational; we derive from that, by our own
arithmetic, that the site is operational. The input scores 0.40 — one aggregator,
no corroboration. The derived status scored 0.40 × 0.40 = 0.16 and was listed as
needing verification on every imported site.

Nothing justifies the second 0.40. It is the same aggregator, counted again for
an inference step that adds no doubt of its own. The product is right when a
weaker document reports someone else's numbers; it is double-counting when the
derivation and its inputs are the same source.

Found by reading the slice-5 golden and asking why a plainly stated fact scored
16%. No other golden moved, which is the check that the change is this narrow.
