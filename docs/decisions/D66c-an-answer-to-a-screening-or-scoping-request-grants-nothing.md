# D66c — An answer to a screening or scoping request grants nothing

- **Status:** Accepted
- **Date:** 2026-11-04
- **Origin:** a review of the UK data-centre scopes after the England sweep
- **Area:** findings

## Decision

- **A decision that answers whether an EIA is needed is `determined`.** If
  the decision line reads as an EIA outcome ("EIA Not Required", "EIA
  Required"), the application is `determined`, whatever its reference or
  proposal says it is, and `eia_required` is recorded from it. `"not required"`
  is no longer read as a grant.
- **A request for a screening or scoping opinion says so in its first
  words, and that outranks the reference.** "Request for (an) (EIA |
  Environmental Impact Assessment) Screening / Scoping Opinion" makes the
  kind `eia_screening` or `eia_scoping` before the reference's suffix or any
  other words are read.

## Why

A check of the UK scopes against their councils' pages, on 4 November 2026,
found four screening or scoping requests recorded as `granted`, and the sites
behind them counted as permitted:

- **Durham, SCR/24/00013.** The proposal starts "Request for Screening Opinion
  in respect of a Reserved Matters submission". "Reserved matters" was read
  first, so the request counted as a reserved-matters application, and its
  decision, "EIA Not Required", counted as a grant.
- **Stockport, DC/088924.** Neither the reference nor the proposal says it is a
  screening request. Only the decision, "EIA Not Required", does.
- **Greenwich, 26/2370/EIA.** Greenwich files a scoping request under `/EIA`,
  the suffix other councils use for a full application with an environmental
  statement. It records its answer as "Decision: Approve".
- **West Lothian, 0346/EIA/25.** This was already recorded as a screening request
  and `determined`. An earlier import had also recorded it as `granted`.

The graph's four rows were corrected by hand on 4 November 2026. This change
makes the importer read them correctly.

## Alternatives

- **Treat every `/EIA` reference as a screening request.** Rejected: Scottish
  and English councils also use `/EIA` for full applications with an
  environmental statement. Only the proposal's words tell them apart.
