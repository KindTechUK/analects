# D36c — The national planning dataset cannot answer this question, so we do not pretend it can

- **Status:** Accepted — replaces the `uk-planning` bullet in the slice-9 plan; amended by D57 (Scottish applications are read from the councils' own portals)
- **Date:** 2026-09-22
- **Origin:** slice 9 build
- **Area:** findings

## Decision

There is no `uk-planning` importer. UK planning applications reach the graph
through `kg check` against the application's own documents, the same way any
other document does.

## Why

The slice was planned around `planning.data.gov.uk`'s `planning-application`
dataset, which advertises 100,627 entities and looked like exactly the primary,
dated, free source the slice's argument rests on.

Downloading it settles the question:

- **Four** local planning authorities contribute, out of roughly 330 in England:
  Camden (77,499 rows), Worthing (13,629), one further authority (7,585) and
  Doncaster (1,914). It is a pilot, not a national register.
- Searching all 100,627 descriptions for "data centre" returns **four** rows, and
  not one is a data center development: two shipping-container cabins, a listed
  building consent for a door between a data centre and a lift motor room, an
  observation to an adjoining borough, and a temporary change of use.
- Scotland is absent entirely, planning being devolved — which the plan had
  already flagged, and which matters most, since the Scottish pipeline is what
  prompted the slice.

An importer over that dataset would have been real code against a real API
returning real rows, and would have answered no question anybody would ask it.
Building it to satisfy the plan would have been the worst outcome available: a
capability that exists, passes its tests, and misleads whoever trusts it.

What replaces it is not a workaround. A planning application is a document with
an author, a date and a reference, and `kg check` already reads documents,
verifies quotes against them and triages what is new — which is what the slice's
own demo does with the developer's consultation page.

Left open in the backlog: a per-council importer, since most UK authorities run
one of a handful of planning portal products with consistent URL shapes. That is
a different job from the national dataset, and worth doing on evidence rather
than on the assumption that a national register exists.
