# D49b — Whether a quote supports its value is sorted by rules, then a checker, and never merges

- **Status:** Accepted — amended by D49g (a value an authority's page shows as it stands is dated by its reading)
- **Date:** 2026-09-23
- **Origin:** slice 26 build
- **Area:** evidence

## Decision

- **Every staged claim gets a support verdict:** `supported`, `unclear` or
  `not_supported`. It is computed from the claim and its own event's quote.
- **The rules come first.** They are deterministic, computed when read, never
  stored:
  - **a number:** every figure in the quote, read in the property's unit (1.2 GW
    is 1,200 MW). An equal figure is supported; figures in the unit, none
    equal, are not supported; no figure is unclear. A year is not a figure.
  - **money:** amount and currency; a different amount in the same currency is
    not supported.
  - **a date, or `valid_from`:** the date at the claim's precision. One other
    date is not supported; several are unclear. A quote that gives only a
    coarser date says so ("the quote gives only 2024-07"), which is the edit a
    reviewer should make.
  - **an enum:** the pack's new `value_phrases` per value ("broke ground" is
    construction; "stood down" is former), plus the value itself. Another
    value's phrase alone is not supported.
  - **a string or relation:** the value, or the entity's name, in the quote.
  - **a status with no `valid_from`** is unclear at best: a step needs its date
    (D49d).
  - **a withdrawal or a derived value** is unclear: those are for a person.
- **Then a checker agent, for what the rules leave unclear.**
  `kg refresh support-brief` lists those proposals with the quote in its context
  on the captured page, and the JSON to return. `kg refresh support-record`
  stores the judgements in a `judgements` log table (schema 11), as the
  checker's own, beside the rule's, never in place of it. The queue sorts by the
  checker's verdict where there is one.
- **Support never merges and never refuses.** It sorts and filters the review
  queue (D49c).

## Why

Hard rule 6 makes sure a quote is really on the page. It does not make sure the
quote says the value: an agent can quote the sentence about grid draw and write
it down as IT power. SAFE and MiniCheck check exactly this per claim, with a
model. kg does not call one (D16), so the rules settle what is mechanical,
which is most of it: units, dates, stage words. A checker agent reads the rest,
and its word is recorded as a judgement by a named agent, not as a fact.

## Alternatives

- **kg calls MiniCheck or a model itself.** Needs a key and a config, makes the
  engine non-deterministic, and makes every golden depend on a stub.
- **Rules only.** Paraphrases ("work on site began this summer") would stay
  unclear, and the reviewer would do the reading the checker could have done.
- **Refuse what is not supported at staging.** Sometimes the rule is wrong and
  the quote is right; support only sorts, and a person decides.
