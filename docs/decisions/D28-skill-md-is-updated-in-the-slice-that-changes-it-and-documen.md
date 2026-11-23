# D28 — `SKILL.md` is updated in the slice that changes it and documents only commands that exist

- **Status:** Accepted — amended by D71 (its options are read from the CLI)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** surfaces

## Decision

`kg help --agent` prints the live command surface as JSON;
a test compares it against the skill to catch drift. Every write command returns
the same one-line summary shape, which the end-of-session report is assembled
from. Errors name the rule that failed and the way out.
