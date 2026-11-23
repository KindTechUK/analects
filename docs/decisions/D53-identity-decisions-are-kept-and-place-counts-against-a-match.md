# D53 — A rejection named at creation is kept, a different place counts against a match, and a renamed candidate is pointed out

- **Status:** Accepted — amends D11b, D13g and D21b
- **Date:** 2026-09-24
- **Origin:** slice 29, from the checkpoint, [redacted — D65] and slice 18 backlog rows
- **Area:** identity

## Decision

- **Naming a candidate in `--rejected-candidates` records the decision.**
  - The creation stages a not-same (`different_from`) for each fuzzy or alias
    candidate it names, in the entity's changeset. `kg dupes` then stops
    proposing the pair. This is what an import's `--new` already did (D31g).
  - Not for a shared external id: two records holding one id is a duplicate in
    the sources themselves, and `kg dupes` goes on showing it.
  - `kg not-same` on a pair already decided reuses the decision.
  - Under a confirm policy the not-same waits for a person, like any identity
    decision. While it waits, `kg dupes` does not propose the pair again.
  - Review still puts a staged look-alike to a person (D33c). There, only a
    merged not-same counts, so the agent's staged word is confirmed with the
    entity, not taken for granted.
- **Separators: a different place counts against a match without ruling it
  out.**
  - A pack lists them under `identity.separators` (datacenter: `locality`,
    `county`). A separator may not also be a discriminator.
  - **When both sides hold one and the values never overlap:**
    - the pair is not promoted on context;
    - a name-score proposal falls to a near miss;
    - the reason says so ("locality differs: arcola / bristow").
    It is never a veto: the candidate stays in view, because one source's suburb
    and another's city can be one place. An external id or alias match is
    unaffected.
  - **A place the query's name contains counts as the query's own** when it
    gives none: "Crusoe Abilene Microsoft campus" is in Abilene, among the
    values the type holds.
  - Candidates rank by status, then fewest disagreeing separators, then score.
- **`county` is filler in the datacenter pack,** so "Leon County" and "Kent
  County" no longer match on the word "county".
- **A sweep candidate close to an earlier one is pointed out, not decided.**
  - This covers a name the resolver would propose, or one whose words sit inside
    the other's, with numbers aside. "Starcloud-1" and "Starcloud satellite" is
    the case.
  - The result carries `looks_like` with the earlier candidate. The researcher
    records it again with `same_as` if it is the same thing.
  - Names numbered differently never count (D36b).
  - It is not a refusal: one candidate would otherwise fail a whole sweep
    record.

## Why

Every question the graph asks twice is research repeated after a resume:
- A rejection made at creation was forgotten, so `kg dupes` asked it again.
- **Place never counted against a match.** Three separate cases:
  - Google Arcola against Google Bristow;
  - a San Antonio site ranked first for an Abilene mention;
  - one developer's county sites proposed as each other.

  Each promoted a pair on shared owner and state. The pack fixtures reproduce
  the first and third without separators and pass with them.

## Alternatives

- **Make locality a discriminator.** A veto would hide a genuine match where one
  source names the suburb and another the city, which is why the backlog asked
  for a signal instead.
- **Refuse a candidate that looks like an earlier one.** A sweep records many
  candidates at once, and one refusal would fail the rest.
