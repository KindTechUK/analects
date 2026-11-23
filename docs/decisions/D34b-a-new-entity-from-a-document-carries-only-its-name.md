# D34b — An entity proposed from a document carries only its name

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 7 build
- **Area:** identity

## Decision

When a mention names something the resolver cannot match, `check` emits an
entity op with the name and nothing else, `rejected_candidates: none`, and marks
the mention `new`.

## Why

A document that mentions a site in passing is not a reason to invent the rest of
it. The temptation is to fill in the country and the operator from the
surrounding mentions, and every one of those would be an inference the document
does not actually make.

The name alone is what the document supports. Under the write policy that
creation waits for a person (D33), and the pack will call it thin — which is the
honest description of a site we know the name of and nothing else.
