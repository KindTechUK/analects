# D40d — A path through a crowded node is shared participation, not a connection

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 13 build
- **Area:** reading

## Decision

The walk records how many entities each node it expands currently reaches. Where
an intermediate node on a returned route reaches more than `CROWDED` (12), the
output says so on the node's own line — *N others reach it the same way* — and
adds a sentence naming the node and telling the reader to read the route as
shared participation rather than a link.

`--max-degree N` refuses to route through any node above N, and the "no path"
text then says how many nodes were skipped.

## Why

Found by reading real output, not by a test. With one Commons division imported,
`kg path` connects any two of the eighty-three members who voted in it, in two
hops — and would connect any two of six hundred and fifty on a full import. The
route is real. Every claim in it is true and sourced. It is also worthless, and
printed in the same shape as the MP-to-donor chain it sits next to, it is worse
than worthless: it makes a coincidence of attendance look like a finding.

This is the failure mode that makes link-analysis tools untrustworthy, and it
cannot be fixed by scoring — each hop is individually well evidenced, so every
confidence number on the crowded route is high. What distinguishes the two cases
is not the strength of the hops but the *width of the node between them*, so
that is what gets measured and disclosed.

Disclosure rather than suppression, because the crowded route is sometimes the
answer: "did these two vote in the same division" is a real question. The reader
is told what they are looking at and given a flag to exclude it.

The threshold is a display decision, not a truth: 12 is low enough to catch a
committee and high enough to leave an ordinary company's handful of sites alone.
