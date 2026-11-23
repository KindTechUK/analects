# D44c — A value its own quote does not contain is flagged, not refused

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 17a
- **Area:** evidence

## Decision

`kg trace` marks a claim whose value is a **string or an entity reference** of at least four characters when that value does not appear in its own quote once normalised. The mark reads: "the quote does not contain X — it locates a passage, it does not state this value". Nothing is refused.

These values are not checked:

- **Numbers.** Units make a substring test wrong: "1.2 GW" is stored as 1,200 MW.
- **Enums.** A status is a judgement about the text: "is not proceeding" is `cancelled`.
- **Values under four characters.** These are codes such as `US`, `VA` or `GB`, which sources spell out.

## Why

`kg add entity --from <event>` cites one event for every field. So Project Flash's county, region and name all cite a quote about "talks of a 50- to 100-megawatt AI data center", which states none of them.

Every check the engine has passed it:

- hard rule 6: the quote is in the page;
- D42: the quote locates a passage;
- `kg audit`: the capture still holds it.

D42 recorded this limit: a quote can be checked to locate, not to support.

For names and references, a substring test is a cheap and honest approximation of "states the value", and it found exactly the problem an audit found by eye. A refusal would be wrong, because a name can be correctly established by a quote that uses a pronoun or an abbreviation. A flag puts it in front of a reviewer.

## Consequences

The fix is to add the value again from the words that state it. The old claim stays, since the graph is append-only, and the trace then shows both, flagged and unflagged.
