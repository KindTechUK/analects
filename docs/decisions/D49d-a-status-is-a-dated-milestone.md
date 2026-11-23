# D49d — A status is a dated milestone

- **Status:** Accepted — extends D13e and D48
- **Date:** 2026-09-23
- **Origin:** slice 26 build
- **Area:** time

## Decision

- **The brief shows a milestone line** when an entity has two or more stages to
  show: `milestones: construction 2025-09-02 · energised expected 2027-06`.
  - It lists each stage reached, in the pack's stage order, dated by when it
    happened (`valid_from`), or `—` when we only know it was reached.
  - Each stage expected (a projection) is shown with its date.
  - Only firm evidence marks a stage reached, as for the timeline (D13e).
  - A stage past the one the entity is in now is left off: that step was taken
    back, and the timeline and `verify.status_backward` say so.
- **A new built-in expectation, `status_dated`,** finds a status known only by
  when a source mentioned it: "status: construction since an unknown date —
  find when it happened". The datacenter pack applies it while permitted,
  under construction and energised; the politician pack while sitting and
  former. Severity 1.
- **A refresh status task asks for the date the step happened** (D49), and a
  status proposal without one is unclear at best (D49b).

## Why

A status we know only from a news article's date says when we heard, not when
it happened. That misdates the dwell and freshness checks, and it makes "under
construction since" read as the date of the article. Most imported and
hand-entered statuses had no date, and nothing asked for one. Making the gap
visible, and making the refresh ask for it, fills the dates in as the ordinary
work goes on.

## Alternatives

- **A milestone table.** Status claims with `valid_from` already are milestones;
  a second store would disagree with them.
- **Require a date on every status.** Many sources do not give one; a status
  without its date is still worth holding.
