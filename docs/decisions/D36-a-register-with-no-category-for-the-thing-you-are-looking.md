# D36 — A register with no category for the thing you are looking for is still the best evidence about it

- **Status:** Accepted
- **Date:** 2026-09-22
- **Origin:** slice 9 build
- **Area:** findings

## Decision

`neso-tec` stores the TEC register's `Plant Type` as **one claim per part**,
splitting on the register's own `;`, rather than as one string. It maps the
register's five project statuses onto pack states that keep them apart, adding
`awaiting_consents`, `consented` and `under_construction` to
`interconnection_request.status` rather than collapsing them.

It writes no `for` edge. Nothing in the register says which site a connection
powers, so nothing in the graph may say it either.

## Why

The GB transmission connection queue is the check on whether a proposed data
center's megawatts are real: the date on the connection is the earliest the site
can draw power, whatever a press release says.

The register has no category for a data center. `Plant Type` is a generation
taxonomy — wind, solar, storage, nuclear — with exactly one load category,
`Demand`, carrying 105 of its 2,198 rows. A data center enters the queue as
`Demand`, normally beside `Energy Storage System` because a battery shares the
site, and the row is named after the battery: `Craigneuk 250MW BESS` is
`Demand;Energy Storage System`.

Stored as a string, that row answers nothing. Split into two claims, `Demand`
becomes a thing you can ask for —
`kg query --type interconnection_request --where "plant_type ~ Demand"` — and
the answer is the closest this register comes to naming a data center. That is
the whole value of importing it.

The statuses went the same way. `Scoping`, `Awaiting Consents`, `Consents
Approved`, `Under Construction/Commissioning` and `Built` are five real states of
a connection, and the pack had five words for a US queue that did not line up
with them. Forcing four of them into `agreement` would have thrown away the
distinction between a project that has planning permission and one that does not,
which is most of what a reader wants to know.

The missing `for` edge is the same principle from the other side. The register
names a substation and a numbered SPV; a site's planning file names a place. A
shared place name is a guess, and hard rule 4 says an importer does not make
those. `kg find` puts the candidates in front of a person instead — and on the
slice's own demo it correctly found none.
