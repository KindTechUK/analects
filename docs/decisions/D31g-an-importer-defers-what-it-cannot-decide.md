# D31g — An importer defers what it cannot decide, and a person's answer closes it

- **Status:** Accepted — extends D22
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** identity

## Decision

Before a record's entity is created the resolver runs. An exact match is used —
an import of something we already hold updates it. Anything weaker is a person's
call, and four rules follow from that:

1. **Subject versus supporting entity.** If the record's *subject* is a close
   call, the whole record is deferred: there is nothing to write it against. If a
   *supporting* entity is (a site's owner, a tenant), only that entity is left
   out, the rest of the record is imported, and the omission is noted.
2. **Dependent records are one outcome, not many.** When a site is deferred, its
   fifty dated observations report "the site was not imported", collapsed to one
   line. They are one decision outstanding, not fifty failures.
3. **The question is about the entities, not the row that raised it.** The
   deferred text names only the two candidates, so twenty rows naming the same
   two companies ask one question — and which row reaches it first, which varies
   between runs, does not create a second copy.
4. **An answer closes it.** `kg import --new "<subject>"` says a person has
   looked and it is its own entity. That records the rejection on the creation,
   writes a `different_from` decision so `kg dupes` stops proposing the pair, and
   closes the open question.

A set-aside note is written against the committed graph, never against ids seen
inside a batch that was rolled back.

## Why

The first full run of the Epoch importer blocked 24 of 86 sites, and most of them
were blocked not by doubt about the site but by one supporting company — Epoch
naming an owner "Google" and a user "Google DeepMind" in the same row. Holding
back everything known about a site because one of its tenants is ambiguous loses
far more than it protects. Rule 1 alone took created sites from 62 to 70.

Rule 3 came from an import that was otherwise idempotent asking the same question
a second time, because the row that reached it first had changed. Rule 4 came
from the loop having no end: the person could answer, but nothing recorded the
answer, so `dupes` and the next import kept asking.
