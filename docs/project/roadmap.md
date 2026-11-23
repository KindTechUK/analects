# Roadmap

Where the build stands and what comes next. How each slice was built is in
[history](history.md); what is true now is in the [design](../reference/design.md);
every decision and its reasons are in the [decisions](../decisions/README.md); known
gaps are in the [backlog](backlog.md).

## Where we are

Analects is built (slices 0–40) and ready to be published. One person and their agents can research an entity or a
field, cite every value to a quoted, captured source, stage and review writes under a
policy, resolve and merge duplicates, audit the archive and trace every decision. A
scope is swept from generated briefs, its gaps found in one pass and refreshed by
agents, and a research run's report is recorded without losing anything in it.
Several people share a dataset as a git log of signed bundles, and a hosted peer
serves it to people who sign in, claude.ai included.

Three data products are built on it:
- **UK data centres** — Scotland (councils' portals, the DPEA, who is behind each
  company, how representatives voted), and England and Wales (every portal product
  the applications are on, the Planning Inspectorate, the national infrastructure
  register and PEDW);
- **UK politicians** — MPs and MSPs, their interests, votes and words;
- **US data centres** — from Epoch's dataset and research runs.

## Definition of done (every slice)

1. Unit tests pass against a throwaway database.
2. All pack `fixtures:` still pass (`analects schema test`).
3. A **golden session** covers the new capability **for both packs**, replayed
   into an empty database with a pinned date and clock, diffed against a
   checked-in snapshot, **and read critically**, not just re-approved. Where a
   capability belongs to one pack, the other pack's goldens stay green instead.
4. The capability works from **both** the CLI and its MCP op, verified by an
   **end-to-end sweep on both packs** before committing (D25b).
5. `skills/analects/SKILL.md` describes only commands that exist; `analects help --agent`
   matches it (drift test).
6. Anything decided along the way gets an ADR in `docs/decisions/`, and
   `docs/reference/design.md` is corrected in the same commit (D30). A gap found and
   not fixed goes in `docs/project/backlog.md`.

A slice that changes no code (slice 20) is done at 1, 2, 5 and 6.

## Next

| Slice | What it adds |
| --- | --- |
| 39 ✅ | **A public release**: an installable `analects` with its packs, task-led docs published as a site with `llms.txt`, licences (Apache-2.0 code, CC-BY-4.0 data), CI and a release check, the backlog triaged, and the tree scrubbed for a fresh public repository ([D65](../decisions/D65-kg-is-published-as-an-installable-tool-with-public-docs-and-nothing-private.md)) |
| 40 ✅ | **The data products complete**: nothing kept local reaches a page; Scotland's sites placed and represented, each with its UK Parliament constituency and a council from its point where none is quoted; a councillor who is also an MSP holds both houses, and a council's own list ends a by-election's predecessor; North Lincolnshire's portal read, England's and Wales's sites recorded for review; and a US site told from its own sources ([D66](../decisions/D66-the-data-products-publish-nothing-kept-local-and-a-site-tells-what-its-scope-holds.md)) |
| 41 | **England's and Wales's representatives**: MPs by Westminster seat, English councillors across their election years, and the Senedd |

## Not planned

- Public contribution: sign-up, voting, vandalism handling, rate limits. It needs
  a dataset licence first (CC0 or share-alike), which D47 leaves open.
- CRDT sync. A union of immutable rows is enough, and last-writer-wins would hide
  exactly the disagreements the graph exists to show.
- Anything from a proprietary source in a bundle, a doc or a test.
