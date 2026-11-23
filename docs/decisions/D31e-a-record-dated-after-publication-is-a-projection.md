# D31e — A dated record from after its source was published is a projection

- **Status:** Accepted — amended by D32b (so is a status read off one)
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** time

## Decision

Where a dataset carries a dated timeline, rows dated after the dataset was
published are stored with `kind: projection`; rows on or before it are `stated`.
The comparison is against the publication date, never against today, so the same
file always imports the same way. `kg import --published-at` pins that date where
the file's own timestamp is not it.

## Why

Epoch's buildout timelines run into the future: "Building 3 is estimated to be
completed" is dated 2027 in a file published in 2026. Stored as fact, a site
reads as though it already had power it does not have. Stored as a projection it
reads as "expected", never contests a stated value, and goes stale on its own
once its date passes — which is what the `projection_passed` rule was built for.

Comparing against today would make the same file import differently depending on
the day, which makes golden sessions untestable and, worse, would silently turn
forecasts into facts as time passed.
