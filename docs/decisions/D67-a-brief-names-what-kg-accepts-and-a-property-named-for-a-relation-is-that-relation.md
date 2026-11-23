# D67 — A brief names what kg accepts, and a property named for a relation is that relation

- **Status:** Accepted — amends D46b
- **Date:** 2026-11-12
- **Origin:** end-to-end sweep: four researchers settling 75 names from outside lists
- **Area:** surfaces

## Decision

The JSON a sweep or refresh brief asks for says exactly what kg will take:
- a document's `source_type` lists every source type the packs declare, not a
  few followed by "…";
- a mention gives `property` for a value and `edge` for a relation, as two keys.
  `value` keeps a bound or a range as the source states it ("up to 225",
  "20-100"), which kg already parses. `note` is prose for the reviewer, such as
  what the value does not say (IT load or grid?). It is not stored with the
  claim, so it never carries a figure.

`check` reads a mention whose `property` is one of the type's relations
(`"property": "developer"`) as that relation, and says so in its detail
("read as the developer relation"). Every other malformed mention is still
refused, with the message it had.

## Why

The sweep brief's mention read `"property": "<a property — OR use \"edge\" for a
relation, never both>"`, and its source type `"<press_release | official_record
| reporting | …>"`. Researchers followed both literally:
- they wrote relations three ways: `"property": "edge"` with `"value":
  "developer: Innova"`, with `"value": "Innova (developer)"`, and as
  `"property": "developer"`;
- they appended prose to values ("225 (basis not stated)"), which is neither a
  number nor a range;
- they invented source types ("company_document", "registry",
  "application_document").

`check` refused each one, and a refused source type loses the whole page. Every
report had to be normalised by hand before it could be recorded. The refresh
brief's relation shape had already been fixed with the D66d slips, but the sweep
brief's had not.

A property named for a relation is unambiguous: the type has no such property,
and the quote states the relation. Refusing it lost evidence for no gain. The
other shapes are not unambiguous ("225 (basis not stated)" is not 225 MW of IT
load), so they stay refused, and the brief now asks for them correctly.
