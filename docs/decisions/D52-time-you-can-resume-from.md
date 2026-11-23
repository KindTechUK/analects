# D52 — Dates compare by the span they name, a source recounting a stage is not disputing it, and a value can end

- **Status:** Accepted — amends D13d and D18
- **Date:** 2026-09-24
- **Origin:** slice 29, from the slice 17a and [redacted — D65] backlog rows
- **Area:** time

## Decision

- **A partial date means the whole span it names.**
  - `valid_from`, `valid_to`, `period` and an `--as-of` date are compared by
    their bounds, never as text: `2026` starts on 1 January and ends on
    31 December, and `2026-06` ends on 30 June.
  - Stored values do not change; only comparisons do.
  - This covers expiry, not-yet-started, overlap, the as-of filter, supersession
    (D13d) and retraction.
- **An undated stage that a source recounts on its way to a dated one is
  history.**
  - This applies where the pack's status machine says the undated stage leads to
    the dated one, both from the same source ("announced last July, now under
    construction since 2026").
  - The undated claim stays on the record and in the timeline, but is left out
    of what is current.
  - The other way round is the present tense and counts: a dated early stage and
    an undated later one ("began in 2025, now operational").
- **Ties on record time are broken by the dates sources gave.**
  - Among values learned at the same time, the one with the later dated start
    ranks first.
  - An undated claim no longer ranks by the day it was recorded, when another
    claim in its group gives a date.
- **A value can end, which is not the same as being withdrawn.**
  - `--ended-on D` says the value stopped on D. `--ended-by D` says it had
    stopped by D at the latest, which is the upper bound a source often gives
    ("left the project months before June").
  - Both are available on `add claim` and `add relation`, the `ended_on`/`ended_by`
    op keys, and MCP `write`.
  - The claim restates the value, with `valid_to` = D and `ended` = `on` | `by`
    (schema 13).
  - The ending closes every agreeing value that started before it. It is history,
    never current, and never contests anything.
  - A group made only of endings is kept only when read at a date its source had
    already published.
  - Read at a date before an `--ended-by` bound, the value still holds, marked
    "may have ended by D". The timeline says "ended (by then at the latest)".
  - `--retract` keeps its meaning: the source withdrew the value.
- **A truth is not out of date because of its own batch.** Claims staged in the
  truth's changeset no longer count as "merged since this was written".

## Why

An agent that resumes from the graph reads its brief as the state of the world.
A false dispute sends it back over settled ground, and a relation it cannot
close reads as still true. Four rows from real research:
- **Jade and Flash read as contested.** The article reporting the new stage also
  named the old one, without a date. An undated claim overlaps everything, so the
  old stage stayed open. Compared as text, `"2026-06-12" > "2026"`, so it could
  even rank as current.
- **[redacted — D65]** "months" before a June report could only be retracted,
  which says the wrong thing.
- **`valid_to: 2026` expired on 2 January 2026.**
- **A truth written with its claims** was flagged stale at once.

On a copy of the real graph:
- Flash reads as cancelled, with no dispute.
- Jade reads as announced, with construction as an unverified update. Its only
  construction source is one local-news report, so D6a still asks for a second
  source before it becomes current. That is the right thing to resume on; a
  dispute was not.

## Alternatives

- **Treat any undated claim from the same source as history.** Without a stage
  order, "began construction in 2025, now operational" would lose its present
  tense. The status machine is what says which way a story runs.
- **A distinct `ended` claim kind.** Kinds say how a value is known (stated,
  projected, derived, rumoured); an ending is a stated fact about when it
  stopped, so it is a flag on a stated claim.
- **Rewrite stored dates to full days.** That loses the precision the source
  gave, which D18 keeps.
