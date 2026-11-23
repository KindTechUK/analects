# D47m — Where someone looked travels with their work

- **Status:** Accepted — implements D47 (part 4); amends D45c (sweeps, candidates and dispositions belong to a changeset)
- **Date:** 2026-09-24
- **Origin:** slice 24 build
- **Area:** foundations

## Decision

- **Every recorded sweep opens its researcher's changeset**, scoped to the
  sweep. The sweep, the candidates it found, the dispositions decided on the
  spot, and anything its documents staged are one piece of work.
  - With nothing staged, that changeset closes at once: there is nothing to
    decide.
  - A candidate added or resolved by hand joins the writer's open changeset.
- **The sweep log travels in that changeset's bundle, signed**, and is loaded as
  it is, whoever sent it. It says where someone looked and what it pointed at,
  not what is true, so there is no status for a maintainer to hold back (D47h).
  New members still arrive as staged entities, under review like anything else.
- **What stays home:**
  - local-only sweeps and candidates, and what was decided about them;
  - every log row of a scope that is not shared.

  A sweep over local-only and shared channels is recorded as **two** sweeps, so
  the local one stays behind without rewriting the other. The changeset's label
  names only the shared channels. A shared scope's earlier log, recorded before
  it travelled or kept back while the scope was private, is gathered into one
  "history of <scope>" changeset when the scope is shared.
- **Verify fails:**
  - a sweep of a scope the dataset does not share;
  - an agent's sweep of a scope it is not listed for.

## Why

- The point of D45c was that nothing is rediscovered: an excluded candidate is
  remembered, and "when did we last look there" has an answer. Between two
  people that only holds if the log is shared. Otherwise the second researcher
  re-finds, re-excludes and re-sweeps what the first already did.
- Putting the log in the changeset gives it an owner, a signature, and the agent
  scope check from D47g, without any new machinery.

## Alternatives

- **A separate "sweeps" bundle kind.** It would need its own ownership and
  checks, which a changeset already has.
- **Hold a non-maintainer's candidates for review.** It slows down the one thing
  the log is for, and a candidate is a pointer, never evidence. What it points
  at still has to be staged and decided.

## Consequences

- `kg sweep plan` says who last checked each channel, and a candidate someone
  else found is "seen before".
- A changeset can now hold only log rows. `close_decided`, `close_if_unused` and
  export count them as work.
- Found by the tests: a mixed sweep's changeset label named the local-only
  channel. The label now names only the channels that travel.
