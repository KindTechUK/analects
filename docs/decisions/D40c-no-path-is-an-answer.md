# D40c — "No path" is an answer, and it says how hard it looked

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 13 build
- **Area:** reading

## Decision

When no route is found, the output reports how many entities were visited and
within how many hops, lists what was deliberately not walked (ended edges and
`--as-of`; rumoured edges and `--include-rumoured`; nodes refused by
`--max-degree`), and says that a connection a person can see and the graph cannot
is a missing relation, to be written with `kg add relation` citing a source.

A search stopped by the visit budget never reports "no connection". It says it
gave up, how far it got, and which flag raises the limit.

## Why

The whole project turns on the difference between "we checked and there is
nothing" and "we do not know". An empty result that reads the same way in both
cases is the exact failure the graph exists to prevent.

It also matters for the question slice 10 left open. "Is SPV GPC 3 Ltd an Apatura
company?" has an answer the graph can give — *nothing here connects them* — and
that answer is worth something only if the reader can tell it apart from the walk
having run out of budget, or from having silently skipped the edge that would
have joined them.
