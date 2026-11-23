# D31j — A name an import matched by is an alias, not a rival for the primary name

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 5 end-to-end sweep
- **Area:** identity

## Decision

When an import resolves a record to an entity that already exists, the name it
used is not written back as a `name` claim:

- a value the entity already answers to, under any of its name fields, is not
  written again — it is already on record;
- any other name is written to the type's alias field.

Edges and every other field are unaffected.

## Why

Epoch calls Google's lab "Google DeepMind". A person records that as an alias of
Google, which is the documented way to answer the importer's question. The next
import then resolved it correctly — and wrote "Google DeepMind" back as a second
`name` claim on Google. The company started rendering under its own alias in
every relation that pointed at it: "owner: Google DeepMind".

The resolver has just told us this entity is already known by another name. That
is the opposite of evidence that its name has changed. This is D20c — a
merged-away name becomes an alias — arriving by a different route.

Found by an end-to-end sweep, not by a test: it needs a real second import after
a real human decision, which is more of the loop than a unit test was exercising.
