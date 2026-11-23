# D19 — Values: units normalised on write, money never converted

- **Status:** Accepted
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** scoring

## Decision

Raw text kept
as `raw_value`. `capex_usd`/`value_gbp` became `capex`/`amount`/`value` of type
`money`, carrying their own currency — the data-center pack is global (D23b), so
conversion would be a silent error. A cross-currency comparison is a `derived`
claim with method `fx_convert` and a dated rate.
- "~200" → point with `approx=true`; "up to 5 GW" → range with `high` only.
- Equality is exact after normalisation, so 96 vs 100 MW **is** contested;
  `approx` values tolerate ±5% (tunable).
