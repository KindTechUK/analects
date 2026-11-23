# D31h — An edge with nothing confirmed still shows its name

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** reading

## Decision

In `kg get`, an edge whose only values are rumoured, unverified or contested
still prints its own line, with an em dash where the confirmed value would be.

## Why

Found by reading a golden, and it had already misled the author of this slice.
A site with a confirmed owner and a speculative tenant rendered as:

```
    owner      Amazon
               ? rumoured: Anthropic (0.20, 1 source)
```

The tenant line had no label, so the rumour appeared to attach to `owner` — it
read as "Amazon owns it, or possibly Anthropic does". Anthropic is a *tenant*,
which is a different claim about a different relationship. A reader has no way to
tell. Indentation is not a label.
