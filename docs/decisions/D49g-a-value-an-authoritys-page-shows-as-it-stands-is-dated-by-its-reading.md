# D49g — A value an authority's page shows as it stands is dated by its reading

- **Status:** Accepted — amends D49b
- **Date:** 2026-11-05
- **Origin:** a review of the UK data-centre queue after a planning re-import
- **Area:** evidence

## Decision

- **The rules do not look for a reading's date in the quote.** A claim's
  `valid_from` is not looked for in its quote when all of these hold:
  - the property is `valid_range`, as a count, a deadline or a decision level
    is;
  - it is not the type's status;
  - its source is an `official_record`;
  - `valid_from` is the day the claim was written.

  The value is still read against the quote as before. When the value is
  supported, the claim is `supported`, "as read on" that day.
- **A status is never dated this way.** It is a step with the date it
  happened (D49d), and the quote must still give that date.
- **Every other `valid_from` is looked for in the quote, unchanged.** A
  decision date, a received date and a press figure dated "today" are all
  still looked for.

## Why

The planning importer dates what moves on a council's page (comments
received, objections, consultation and determination deadlines, the decision
level) by the day it read the page. No page prints that day, so D49b's date
rule left every such reading `unclear`.

On 4 November 2026 a re-read of 62 sites' applications staged 323 proposals.
244 of them were unclear for this reason alone: the figure was in the quote,
and only the reading date was not. A person had to clear them by hand, or an
agent had to be sent to read pages that said exactly what the claim said.
Under this rule all 244 are `supported`, and the queue holds only proposals
that need a judgement.

## Alternatives

- **Check the reading date against the `reads` log.** Rejected: `reads` is this
  machine's request log and is never exported, so support would then differ
  between copies of the dataset. A capture is no help either: an unchanged page
  keeps its first capture's date.
- **Stop the importer staging a re-reading that agrees with a held value.**
  Rejected: a fresh reading is what keeps a count or a deadline from going
  stale (D48).
- **Accept any `valid_range` claim dated the day it was written.** Rejected: an
  agent could date a figure from an old article "today", and the rule would
  then pass a date nobody stated. Only an authority's own page shows its
  values as they stand.
