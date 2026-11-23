# D35d — A value we worked out says so on the page

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 8 build, reading real output
- **Area:** reading

## Decision

`kg get` and `kg brief` mark a current value `[derived]` when **every** claim
behind it is derived. One stated source among them and the mark is dropped: it
is then a stated value that some working happens to agree with.

## Why

A Commons division's `result` is not published. The API gives `AyeCount` and
`NoCount`, and the outcome follows from them, so the importer stores `result` as
a `derived` claim with its method and the two count claims it was computed from.

On the page it then read:

```
  result       rejected  (0.85, 1 source)
  ayes         270  (0.85, 1 source)
```

Three facts, presented identically, and one of them is ours. `kg history` had
always shown `[derived]` and the method; the brief — the thing anyone actually
reads — had not. A reader deciding whether to trust "rejected" could not tell it
apart from a number the House printed.

The marker is not about doubt. A derived value can be perfectly reliable, and
this one is arithmetic on two integers. It is about provenance: the graph's whole
claim is that you can always see where a value came from, and that has to survive
into the compact read, not only the long one.

Found by reading the slice-8 output rather than by a test. It also turned up a
disclosure nobody had asked for: every Epoch site's `status` is derived from the
timeline rows (D32b), and had been showing as though Epoch had stated it.
