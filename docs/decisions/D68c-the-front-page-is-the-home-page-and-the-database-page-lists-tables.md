# D68c — The front page is `/`, grouped by pack; the database page is its tables

- **Status:** Accepted — amends D54 (where the front page is shown, and how it is laid out)
- **Date:** 2026-11-15
- **Origin:** browsing the UK graph in Datasette: `/` and `/graph` showed the same page
- **Area:** surfaces

## Decision

- **The front page is the home page.** In Datasette, that is `/` for
  `kg views browse` and `/data/` on a hosted peer.
  - It is titled by the graph's own title (D68).
  - "What it holds" gives one heading per pack in use: the first sentence of the
    pack's description, or "Shared by every pack" for a pack without one.
  - Under each heading come the pack's types, with their counts, breakdowns,
    totals and most-connected entities, and then the scopes that track them,
    as "Tracked: <scope> — N <type>: <criteria>". The separate "Being tracked"
    section is gone.
  - Packs with tracked scopes come first, being what the graph is for; then
    the pack holding the most.
- **The database page (`/graph`) is the tables.** Its description is one line:
  "The tables and views behind <title>. Start from the front page…", linking
  back. Datasette then lists the tables, views and saved questions.
- **`kg views export` writes the same `metadata.json`,** so an exported file
  opened in Datasette reads the same way.

## Why

- **One page shown twice made `/graph` a dead end,** and a reader had no way to
  tell the two apart.
- **A flat list of types read as one domain.** A graph built on several packs
  (data centres, plus the politicians who voted on them) needs to say which
  types belong together, and which scopes follow which.
- **Ordering by count put the politics pack first on the UK graph.** That graph
  is about data centres; the 1,112 people came in only because they voted on
  them.

## Rejected alternatives

- **Redirecting `/graph` to `/`:** Datasette's own table list is the way into
  every table, the hidden internals aside, and a reader running SQL needs it.
- **Template overrides:** D54 kept the pages to metadata, so that any Datasette
  reading an exported file shows them the same way. That still holds.
