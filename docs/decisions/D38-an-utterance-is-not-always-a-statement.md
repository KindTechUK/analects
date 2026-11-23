# D38 — An utterance is not always a statement, and a skip is reported

- **Status:** Accepted — extends D22
- **Date:** 2026-09-22
- **Origin:** slice 11 build
- **Area:** findings

## Decision

The `hansard` importer skips a contribution Hansard attributes to a member
**`(in the Chair)`**, and the skip is counted and reported like any other
outcome. `Record.skip` carries the reason, so an importer can say "this row is
in the source and I am deliberately not storing it".

## Why

Hansard attributes every utterance to the member who made it, including the ones
they make while chairing a debate. The record distinguishes them itself: a
substantive speaker is `"Chris Hinchliff (North East Hertfordshire) (Lab)"`, and
a member keeping order is `"Karl Turner (in the Chair)"`.

Karl Turner sits on the Panel of Chairs — which this graph already knew, from the
slice-8 Members API import — so all six of his contributions in the captured
response are procedural: "Order.", "I remind Members that they should bob if they
wish to be called." Stored as `statement` entities with `topic` taken from the
debate, they would put him on record as having spoken about farming, and about
public libraries, when what he said was "Order."

The marker is the source's own, which is what makes this a reading of the record
rather than a filter of ours. Nothing is guessed from the text.

**The skip had to be visible.** The first version simply did not yield those
records, and the import reported `created 0` — indistinguishable from an empty
search, a broken query or a bad file. A source that holds rows we will not store
must say so out loud:

```
import hansard: skipped 6
  skipped: 6 records (Karl Turner in the Chair, Farming: Financial Sustainability
    … Public Libraries: Bournemouth East) — Hansard attributes this to the member
    in the Chair: keeping order is not a statement of view
```

The same mechanism is available to any importer with rows it should not write.
