# D39c — An aggregator's citation is parked, not dropped

- **Status:** Accepted — closes the slice-5 gap
- **Date:** 2026-09-22
- **Origin:** slice 12 build
- **Area:** findings

## Decision

The Epoch importer parses the `Selected Sources` column and attaches one note to
each site: *Epoch cites N document(s) for this site that we have not read*, with
the titles and URLs, filed under a new defer reason `unread_source`. It is
attached to the entity, so it appears in that site's brief beside the Verify
line rather than in a global pile.

## Why

This was the oldest open gap in the project, from slice 5: "Epoch cites a primary
document per site — air permits, WSJ — and we store its aggregator row and never
follow the link, so every imported value sits at 0.40 and lands in Verify."

The importer was reading that column and throwing it away. A site's brief said
fourteen properties rest on epoch.ai alone, and gave no hint that epoch.ai had
named an air permit, an SEC filing and the builder's own project page for those
very properties. The information to fix the problem was in the file we imported
and was discarded at the door.

A parked note was the right shape because the existing machinery already does
everything needed: notes are staged like claims, attached to entities, shown in
the brief, and closed by `kg defer resolve` rather than edited. Nothing new had
to be built to make a citation visible.

Measured on the demo: following one of the three documents Epoch cites for
OpenAI Stargate Abilene took `locality` from `(0.40, 1 source) [unverified]` to
`(0.79, 2 sources)`, and the Verify line from fourteen properties to twelve.

**Known limitation.** The note is one per site, not one per document, so reading
one of three cannot partially close it. Per-document notes would be three times
the noise for a gain nobody has asked for yet; backlogged rather than guessed at.
