# D33d — A claim moves with the entity it describes

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 6 build
- **Area:** writes

## Decision

A claim cannot merge while the entity it describes is still staged: it waits,
with that as its reason. The other direction holds too — confirming an entity
merges the claims that were waiting only on it.

`kg merge --confirm <op>` accepts every row of one operation, which is how a
person says "I have read the review of these eighty new sites" without naming
eighty ids. Entity merges are still beyond it (hard rule 4).

## Why

The first version judged rows independently, and `kg merge --all` merged a
site's claims while holding the site — leaving merged claims hanging off an
unmerged entity, which is not a graph. The golden session caught it: a confirmed
site read back as "(no merged claims yet)".

`--confirm` came from the same session. Having been asked about two new entities,
the only ways to accept them were to name both ids or to loosen the policy
globally. Neither is what the person meant.
