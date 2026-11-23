# D38b — A name is cut when it labels somebody else's line

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 11 build, reading real output
- **Area:** reading

## Decision

An entity's name is truncated to 90 characters, with an ellipsis, wherever it
stands in as a **label** — on a relation line, in a `kg query` listing, in the
MCP `query` result. Reading the entity itself still returns every word.

## Why

A `statement` is named by the words that were said: the pack's
`name_fields: [quote]`, because there is nothing else to call it.

The energy minister's answer about data centres runs to about fifteen hundred
characters. On the page it looked like this:

```
  relations:
    holds      Minister of State (Department for Energy Security and Net Zero)
    declared   A trustee of Glasgow Disabled Scouts…
    made       The hon. Gentleman asks a number of important questions about the
               role of data centres in the future of the country. First, there is
               a real opportunity if we get this right, but I take his challenge
               … [and on, for another fourteen hundred characters]
```

One relation buried the other two. `kg query --type statement` was worse: a list
of nineteen contributions is a wall of speeches with no way to see what is in it.
And the brief is capped near 400 tokens on purpose (D14f) — a single relation
label was blowing through the entire budget.

Truncation belongs in the **rendering**, not in the data or the pack. The
statement's `quote` claim keeps every word, `kg get <statement>` prints it, and
the quote check still runs against the full text. Only the label is cut.

The MCP `query` result is truncated too, for the same reason rather than a
cosmetic one: the caller is an agent with a context budget, and it can ask for
any statement in full by id.
