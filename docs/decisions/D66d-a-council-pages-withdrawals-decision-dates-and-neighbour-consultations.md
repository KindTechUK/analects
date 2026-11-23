# D66d — A withdrawn application is withdrawn, a decision is dated by its decided date, and a neighbour's consultation names no authority

- **Status:** Accepted — extends D66c
- **Date:** 2026-11-05
- **Origin:** clearing the UK data-centre review queue after a planning re-import
- **Area:** findings

## Decision

- **A withdrawn application is `withdrawn`.** If the page's status reads
  "Withdrawn", or its decision says withdrawn, the permit is `withdrawn`,
  whatever kind it is. Before, a screening or scoping request with any
  decision was `determined` before its status was read.
- **A decision is dated by the day it was decided.** A status of `granted`,
  `denied`, `determined` or `withdrawn` takes its `valid_from` from the page's
  decided date: "Decision Issued Date", "Decision Date" or Ocella's "Decided".
  A status is a dated step (D49d). The eia_required claim from the same page
  was already dated this way. With no decided date on the page, the status
  stays undated.
- **A neighbouring council's record of being consulted names no planning
  authority for the site.** Such a record is any of these:
  - a reference ending `/ADJ`, `/ADJLPA` or `/NAC`, or Ealing's run-on
    `…CONS`;
  - a proposal starting "Consultation on" or "Consultation from";
  - a proposal that says "Out of Borough Consultation" or "Adjacent authority
    consultation" anywhere in it.

  The record, its link to the site and its dates are kept, since it shows a
  neighbour was consulted. The site's `planning_authority` comes only from the
  deciding council's own record.

## Why

The review on 4 and 5 November 2026 found each of these in the graph:

- **Havering, Z0002.23.** The page shows a scoping request as "Status:
  Withdrawn", closed 07-02-24. It was recorded as `determined`, and corrected
  by hand.
- **Undated decisions.** Six decided applications were staged with no date, so
  each was unclear (D49d) until an agent added the date the page gave: Redcar's
  R/2026/0337/FFM, four in Buckinghamshire and North Ayrshire's 26/00138/EIA.
- **Neighbour consultations.** North Tyneside's 26/00944/ADJLPA (a
  Northumberland scheme) and Barnet's NAC record (a Brent scheme) set those
  sites' planning authority, and both were corrected by hand. A re-read then put
  North Tyneside back. The same check found three more:
  - Surrey Heath's 25/1195/PCA ("Consultation from Runnymede Borough Council");
  - Hillingdon's 39705/APP/2025/3234 ("OUT OF BOROUGH CONSULTATION FROM
    HOUNSLOW");
  - Ealing's 233930CONS ("Out of Borough Consultation by the London Borough of
    Hounlow" [sic], at the end of its proposal).

  A Hertsmere `/ADJ` record may have done the same for South Mimms.

## Alternatives

- **Drop neighbour-consultation records altogether.** Rejected: that a
  neighbour was consulted, and what it said ("No Objection"), is evidence about
  the scheme. Only the authority is wrong.
- **Date a decision by the day it was read.** Rejected: a status is a step
  dated by when it happened (D49d), and the page gives that date.
