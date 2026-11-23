# D67e — A subset name is not a proposal on its own

- **Status:** Accepted — amends D11b and D53
- **Date:** 2026-11-12
- **Origin:** end-to-end sweep: a researcher's new site was refused as "maybe" a different one
- **Area:** identity

## Decision

In the resolver's fuzzy layer, when one name's words, filler aside, all sit
inside the other's, the words left over decide:
- if they are only the type's `qualifiers` (a new optional
  `normalisation.qualifiers`: north, phase, building, II…), the place or
  operator (the values of `strip_fields`), or numbers and codes with a digit in
  them ("DC1", "LON6"), the score stands as before;
- if any other word is left over, the result is a near miss at most, never a
  proposal, and its reasons say which words ("words of its own: wexham").

Every pair of names is weighed: an entity with several names (an alias) is
judged by the best pair that leaves no word of its own, so the verdict never
depends on which name comes first.

This applies only to a type whose pack names `qualifiers`. The data-centre pack
names them. A type that names none, such as organisations, keeps the plain
score: "Crusoe" inside "Crusoe Energy Holdings" is still a proposal for a person.

## Why

`token_set_ratio` scores 1.0 whenever one name's words are a subset of the
other's. "Wexham Road Data Centre Campus, Slough" scored 1.00 against "Slough
Road data centre": after filler, {wexham, road, slough} contains {slough, road}.
So `check` called a researcher's new site "maybe" the existing one, staged
nothing, and the site had to be created by hand naming the false match.

A word left over that is neither a qualifier nor the place names something the
other name does not: here, a different road. A qualifier only tells a part from
the whole ("Abilene North" against "Abilene"), and that stays a proposal for a
person to decide, as D11b intends. Organisation names routinely add descriptive
words that do not name another thing ("Energy", "Holdings"), so the rule is opt-in
per type.
