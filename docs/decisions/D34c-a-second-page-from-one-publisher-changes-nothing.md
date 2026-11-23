# D34c — A second page from one publisher is not a second source

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 7 build
- **Area:** evidence

## Decision

`check` reports a value we already hold from the same **domain** as `unchanged`
and emits no op. `corroborates`, with an op, is for a value from a publisher we
have not already heard it from.

## Why

Independence is by domain (D6): two documents from parliament.uk count once in
the noisy-OR, so a claim quoted from a second page of the same site cannot raise
confidence by a single point. Proposing the op anyway would add a row that
changes nothing and ask a person to read it.

Found by checking a captured Parliament biography against a member already
imported from the Parliament overview. Eight ops came back; two were worth
having. Matching by URL first, then by domain, was the difference.
