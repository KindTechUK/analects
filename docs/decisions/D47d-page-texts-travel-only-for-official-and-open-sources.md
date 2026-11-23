# D47d — Page texts travel only for official and open sources; one not shared is "not held here", not missing

- **Status:** Accepted — implements D47 (its open question on captures)
- **Date:** 2026-09-23
- **Origin:** slice 22 build
- **Area:** evidence

## Decision

- **The rule is `captures:` in `dataset.yaml`.** A reading of a source (a
  capture, or a legacy snapshot) travels with its text if either of these holds:
  - the source's type is in `share_source_types`, by default `official_record`
    and `primary_filing`;
  - its domain is in `share_domains`, by default Parliament, `gov.uk`, `*.gov`,
    Companies House, NESO and Epoch AI (CC-BY).

  Anything else — press, company newsrooms, trackers — travels as the quote, the
  locator and the **sha of the reading** it was checked against.
- **A rebuilt graph keeps a withheld reading as a stub** (`captures.withheld`):
  its sha, its length and when it was captured, with no text. The event keeps
  `quote_verified`, because the quote was checked against the full text by the
  person who staged it.
- **`kg audit` gives a withheld reading its own outcome.** It is reported as
  **NOT HELD HERE**, with the source and a count. That is distinct from CANNOT BE
  PRODUCED, which still means a quote is in no text we hold. The audit says how
  to re-check it.
- **`kg trace` marks the capture** `(not shared)`.
- **Anyone who has the page can fill it in.** Supplying the text (`--text-file`)
  whose sha matches the stub fills it in, the same backfill a source snapshot
  already gets.

## Why

Most of what the graph cites is press. A private team could pass press pages
around, but a dataset is meant to outlive the team. Shipping full news articles
would be a redistribution that has to be undone before any public release, and
undoing it later means rewriting the log.

Official records and openly licensed data are different. They are free to share,
and they are what a claim most often rests on when it matters. The quote itself
is short and cited, which is how every other research dataset handles
copyrighted sources.

Keeping the sha is what keeps an unshared reading honest. A second person
cannot re-read it from the dataset, but they can prove whether the page they
fetch is the same reading. A matching sha fills the stub back in, and a
different sha is a page that changed (D41).

## Alternatives

- **Share every capture.** Simplest, and everything can be re-checked offline,
  but press articles would have to be purged before any public release.
- **Share nothing.** Nothing could be re-checked without refetching, and a
  paywalled page cannot be refetched at all.
- **Treat an unshared reading as missing.** Every press-backed quote would then
  appear under CANNOT BE PRODUCED, burying the one real failure among hundreds of
  expected ones.
