# D8b — Sets drop members whose validity has ended

- **Status:** Accepted — amends D8
- **Date:** 2026-09-18
- **Origin:** politician catch-up
- **Area:** scoring

## Decision

Expiry was only checked
for single values, so a party left in 2023 and a ministerial post held until 2022
still showed as current. `--as-of` still shows them for their period.
