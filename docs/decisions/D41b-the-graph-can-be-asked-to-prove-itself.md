# D41b — The graph can be asked to prove itself

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 14 build
- **Area:** evidence

## Decision

`kg audit` (MCP: `read op=audit`) re-runs hard rule 6 over everything already
written: for every event the graph holds, are the words it quotes still present
in a capture of the source it cites?

It reports three things, kept separate because they mean different things:

- **Cannot be produced** — the quote is in no capture we hold. This is a defect.
  The CLI exits non-zero on it.
- **Read more than once, and the readings differ** — information, not a fault. It
  dates a page that changed, or names a document queried twice.
- **Written with no text to check against** — nothing to re-check. Already priced
  in: those events score lower and sit under Verify.

## Why

Hard rule 6 runs once, at write time. That is the right place for it, but it
means the guarantee is only ever as good as the archive was at that instant —
and before D41 the archive could quietly stop supporting a quote that had been
checked correctly.

An archive whose contents cannot be re-examined is a claim about the past rather
than evidence. `kg audit` makes the guarantee standing rather than momentary, and
it is the only thing that can find the damage in a database written before D41,
where the missing capture is simply gone.

The audit is also what makes "quote not found" trustworthy as a refusal. A reader
who sees that message needs to know the engine checked every reading of the
source, not just the most recent one.
