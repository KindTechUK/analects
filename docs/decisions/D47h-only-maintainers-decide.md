# D47h — Only maintainers decide

- **Status:** Accepted — implements D47's review model
- **Date:** 2026-09-23
- **Origin:** slice 23 build, the user's choice
- **Area:** writes

## Decision

When bundles are loaded, by `kg rebuild` or `kg pull`, a changeset bundle signed
by a **non-maintainer** is treated as a proposal:

- Its rows arrive **staged**, with no `merged_at`, whatever the contributor did in
  their own graph.
- Its reviews are neither loaded nor applied. They stay in the bundle as that
  person's own record.
- Its changeset is marked `sealed`.

A **decisions** bundle counts only when a maintainer signed it: verify fails any
other, and loading skips it. Maintainers' reviews replay as in D47c.

Roles are read from the **current** `contributors.yaml`. Promoting a researcher
to maintainer therefore makes their earlier merges count on the next rebuild.
This is deliberate: the log records what they did, and the roles say whose
decisions the dataset accepts.

## Why

A researcher's personal write policy decides what lands in their own graph. It
cannot decide what the shared dataset asserts, or the dataset would say whatever
the most permissive person's kg.yaml says.

Keeping the proposal and the decision apart means the log carries both:
- the work, with who proposed it;
- the verdict, with who made it.

This is the MusicBrainz edit/vote split and GitHub's author/merger split, applied
to rows.

## Alternatives

- **Trusted researchers' evidence merges count upstream.** That means less review
  work. It was set aside so that what is current in the shared log depends on
  maintainers alone. The contributor-scaled policy (D47k) already lets evidence
  land by policy the moment a maintainer runs a bulk merge.
