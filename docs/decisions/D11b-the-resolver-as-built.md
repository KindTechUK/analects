# D11b — The resolver as built

- **Status:** Accepted — amended by D32f (a value most of a type shares is not evidence) and D53 (separators: a different place counts against a match) — amends D11; amended by D56 (an exact name is an alias match even when stripping empties it)
- **Date:** 2026-09-18
- **Origin:** slice 4 build, fixtures and real-MP golden
- **Area:** identity

## Decision

- **Names** are compared as token lists: case and punctuation folded, the pack's
  `normalisation.filler` dropped, and — for the alias layer — the values of the
  pack's new `normalisation.strip_fields` removed (an operator prefix, a place
  suffix), so "Serverfarm CTX2" and "CTX2 Houston" are one site.
- **Vetoes** compare every value each side has ever held: a discriminator vetoes
  only when the two sets never overlapped. A veto is reported when it decided
  something — a name at least a near miss — not for every entity in another country.
- **Blocks** narrow the fuzzy layer only; a blocking group the query cannot
  evaluate (it has none of those fields) does not narrow anything.
- **Context promotion:** a near-miss name is promoted to a proposal when two or
  more independent context fields agree. Each base field counts once
  (`constituency_at_date` is `constituency`), and a field whose shared value is
  already part of both names (a surname) does not count.
- A candidate is shown by its primary name field, never by whichever alias the
  database returned first.

## Why

The pack fixtures (QTS DC1 / ATL2) needed context promotion; real data (Natalie
and Charlie Elphicke, both MPs for Dover) showed it double-counting, and would have
proposed two different people as one.
