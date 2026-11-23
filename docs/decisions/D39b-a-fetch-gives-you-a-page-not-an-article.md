# D39b — A fetch gives you a page, not an article

- **Status:** Accepted — amended by D58 (a PDF is read for its text layer; a scanned one is refused)
- **Date:** 2026-09-22
- **Origin:** slice 12 build, reading what came back
- **Area:** evidence

## Decision

`--fetch` provides text for a quote to be **checked against**. It is never a
source of claims on its own, and nothing in the engine extracts values from a
fetched page. Hard rule 6 applies to fetched text exactly as it does to
`--text-file`.

## Why

HTML to text is tags stripped and whitespace folded. What that yields is the
whole page: navigation, cookie banner, "Industries we serve", footer. The
Mortenson page this slice was built around carries roughly eighteen hundred
characters of menu before a word about Abilene.

So a fetch cannot be trusted to have produced *the document*. It has produced
the bytes at a URL. Someone still has to read it and choose the words that
support a claim — which is what the mentions contract already requires (D16),
and what the quote check enforces.

The slice's own golden shows why this matters, with a mistake worth keeping. The
page says the builder constructed "a 12.5-acre, 1 GW, 345 kV greenfield
substation". A reader skimming for numbers files that as the site's power. It is
not: it is one substation among several, and the site's IT power is 421 MW. The
golden asks for `it_power_mw = 1000` with the quote "a 1 GW campus at Abilene" —
a sentence that page never wrote — and it is refused. Hard rule 6 caught a
misreading it was not designed to catch, because an invented paraphrase and a
genuine misunderstanding fail the same test.

A page that comes back empty once the markup is removed — a PDF, or anything
rendered by JavaScript — is refused with that explanation rather than stored as
a blank document.
