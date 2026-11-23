# D47k — Review scales with who sent the work, and agents serve probation

- **Status:** Accepted — extends D33 (the write policy); tightens only, like its escalations
- **Date:** 2026-09-23
- **Origin:** slice 23 build
- **Area:** writes

## Decision

When a graph belongs to a dataset with contributors listed, each staged row is
also judged by its changeset's owner:

- **Not listed:** it waits: "X is not a listed contributor".
- **Researcher:** their judgements wait for a maintainer (entity, truth, closure,
  same_as, unmerge, different_from), **even under the maintainer's
  `write_policy: auto`**. Their evidence follows the maintainer's policy.
- **Agent:** everything it stages waits while it is **on probation in that
  scope**, that is, until a maintainer has accepted `probation_rows` of its rows
  there. The count comes from `reviews`, so no extra state is kept. The reason
  reads "tdlr is on probation in kilbrae-us (12 of 25 accepted)".
- **Paused agent:** everything waits, whatever its count.
- **Maintainer:** unchanged.

Probation is per agent and per scope. Trust earned in one scope never carries to
another. A maintainer's own agents serve probation too, because an agent is a bot
whoever runs it.

A person can still accept a batch they have read (`--confirm <op>`), or land rows
by naming them. Both are a person acting.

## Why

MusicBrainz scales review by what an edit does, and Wikipedia and Wikidata
approve a bot per task after a trial run and stop it on objection. Both apply
here:

- a judgement needs a maintainer;
- evidence from a known person can land by policy;
- an agent earns trust in one scope at a time;
- a pause stops an agent without touching anything else.

## Alternatives

- **A trust score per contributor.** Opaque, and it rewards volume, which is
  exactly the pressure DoltHub's bounties created. Counting rows a maintainer
  accepted is plain and auditable.
