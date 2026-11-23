# D59 — An outside list is a channel, and how much of it we hold is a count

- **Status:** Accepted — amends D45c and D57; amended by D64 (England's and Wales's councils and postcodes are in the place lists)
- **Date:** 2026-09-28
- **Origin:** slice 34. The person compared the public site's 23 Scottish sites
  with a BBC map of 39, and asked why we surfaced so many fewer and how to
  treat the BBC's list as eval data.
- **Area:** surfaces

## Decision

- **An outside list is a discovery channel of its own:** a newsroom's map, a
  campaign's tracker, a consultant's report.
  - Every name on it is recorded as a candidate on that channel through
    `kg sweep record`, with `member` where it is one of ours.
  - A name is only a pointer. The list's coordinates, phases and figures are
    its publisher's and are not stored. Each site is confirmed from its own
    primary page.
- **How much of a list the scope holds is a count, not a judgement.** Every
  candidate ends in one disposition (D45c):
  - `matched` or `added` means it is held;
  - `excluded` by a rule, or a `duplicate`, means it is out of scope;
  - `unsourced` (we looked and no primary page says it) and `open` count
    against us.

  `list_recall` reports, per channel, held out of in scope (all names less
  the out-of-scope ones). `kg sweep plan` shows it as "found against each
  channel's names". The research prompt gives one line per shared list under
  WHAT WE HOLD. A list kept local is counted, and never appears in a prompt.
- **A phase on a list is matched to its campus.** A separately named building
  is not: the pack's identity note already says so, and `_looks_like` keeps
  numbered names apart.
- **The Scottish channels now look beyond planning.** The pack adds four
  channel templates for `region=Scotland`:
  - `operators`: the operators' own site lists, for the operating estate;
  - `scottish-press`;
  - `parliament-briefings`: SPICe and Government answers;
  - `outside-lists`: how to check against one.
- **Region is derived from the council, in the engine.** The pack carries a
  place list (`places: {Scotland: [the 32 councils]}`). `scottish-planning`'s
  finishing step derives `region` and `country` for a site whose quoted
  council is on it, method `council_in_scotland`, its input the council claim.
  This replaces the hand step D57 described, and amends D57.
  - An operator's page gives an address, not a nation. So the pack also lists
    postcode areas by nation (`postcodes:`), districts before areas: TD15 is
    in England. `kg sweep record` derives the region of a site whose quoted
    address carries one (method `postcode_in_scotland`).
- **Confirming an entity releases its own claims, and nobody else's.** Until
  now, `kg merge <entity id>` released every waiting claim the policy would
  pass, in every changeset. Rehearsing this slice's recording on a copy of the
  graph merged the name of an organisation in another person's unreviewed
  changeset. Release now covers
  only the claims on the entities just confirmed (D33d).
- **Candidates carry a UK site's council.** `RESULTS_SHAPE.fields` gains
  `planning_authority`, and says region is a state, province or UK nation, so
  auto-matching and machine exclusions can see it.

## Why

- **The gap was setup, not engine.** Every Scottish channel was a planning
  channel, so the 15 data centres operating for years were invisible to all of
  them. The seeding step made a site only from a council application page,
  so the eight sites run 1's report named with no application were dropped.
  None was kept even as a candidate, so nothing recorded what had been seen.
- **The comparison had no number.** "We hold fewer" was an impression until
  every name had a disposition.
- **The BBC's own list has errors:**
  - two sites share one point;
  - one site sits at another's coordinates;
  - one operating site is listed twice under two names.

  So it cannot be a gold standard, only a list of pointers, each checked.
  Recall against it measures how much we have checked and found, not
  whether the BBC is right.

## Alternatives

- **Import the list.** The rows would carry a newsroom's errors in as facts,
  cited to a map that states no source for them.
- **A new `kg eval` command.** This is the same data as candidates and
  dispositions. A second surface would drift from the first, and the person
  asked for fewer commands, not more.
- **Coverage alone** ("the set is N", D45b). A count says how many are
  missing, not which. The list's names say which.
