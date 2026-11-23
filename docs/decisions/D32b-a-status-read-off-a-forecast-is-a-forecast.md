# D32b — A status read off a forecast is itself a forecast

- **Status:** Accepted — amends D31e
- **Date:** 2026-09-21
- **Origin:** checkpoint — first real sessions
- **Area:** evidence

## Decision

Where the Epoch importer derives a site's status from its operational-building
count, the derivation takes the kind of the row it came from: `derived` for an
observation, `projection` for a forecast.

## Why

D31e made the numbers on a forward-dated row projections but left the derived
status as `derived`, so it competed for current. Combined with the engine gap in
D32, a campus where nothing had been built read as operational.

The rule generalises past this importer: an inference is not better evidence than
what it was inferred from. A value derived from a forecast is a forecast.
