# D14g — Notes are staged, and closed by new rows

- **Status:** Accepted — implements D14a, D14b, D14c
- **Date:** 2026-09-18
- **Origin:** slice 3 build
- **Area:** reading

## Decision

Compiled truth, deferred items and open questions are each their own table, staged
and merged like claims. Closing one is a new staged row in `closures`, never an
edit:

- a deferred item is **resolved** `--into` a claim or entity, or **dropped** `--why`;
- a question is **answered** `--from` an event, or **dropped** `--why`.

An item takes one closure. Merging a closure pulls in the item it closes (and the
event it cites); rejecting an item rejects its staged closure; rejecting an entity
rejects its staged notes. A compiled truth shows the date it merged and warns when
claims have merged since. Deferred items attached to no entity are listed by
`kg brief --deferred`.

## Why

The append-only rule (hard rule 2) covers everything the graph records, not just
claims: "we dropped this question because…" is itself something someone may need
to see later.
