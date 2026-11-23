# D37 — The company register is what turns a name into a node

- **Status:** Accepted — amended by D61 (the API now reads who controls each company; individuals are counted, never named)
- **Date:** 2026-09-22
- **Origin:** slice 10 build
- **Area:** findings

## Decision

`companies-house` imports the free bulk product — `BasicCompanyData`, published
as CSV under the Open Government Licence and needing no API key — into
`organisation` entities carrying `companies_house_id`, `registered_office`,
`company_status` and `incorporated_at`.

**A previous name becomes an alias.** The register publishes every former name a
company has traded under, with the date it changed. A renamed company is the same
company, so those names resolve to it.

## Why

Every other source in this project names companies in prose and leaves them as
strings. An MP declares a donation from "Neil Hudgell Limited"; the grid queue
says a connection is held by "Apatura Project 21 Ltd"; a planning file names a
developer. Until a company number is attached, each of those is a name that
happens to look like other names, and two packs that describe the same company
cannot know it.

With the register imported, they do. On the slice's own run, `companies_house_id`
for the MP's declared donor reads `07078429 (0.98, 2 sources)` — the Register of
Members' Financial Interests and Companies House, two registers with no knowledge
of each other, agreeing on a number. That is the `organisation` type doing the job
it was shared across packs to do.

**Keyless matters here.** Companies House's REST API needs a key, and the slice
was deferred once on exactly that ground: nothing ships untested against its real
source. The bulk product removed the obstacle rather than working around it.

**Previous names earned their place immediately.** `Apatura Ltd` was
`Green Power Consultants Holding Ltd`, and six companies in the subset were
renamed out of `GPC`. None of that is inference: the register dated and published
each change. It is also the only real evidence this slice found for the question
slice 9 left open, which is the argument for importing a field that looked like
housekeeping.

The bulk product is a monthly snapshot and carries no ownership. Persons with
significant control are a separate 2.3GB download, backlogged — that is what
would settle a question this slice can only sharpen.
