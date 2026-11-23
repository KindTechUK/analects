# D14e — "Required but missing" means never stored

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** real-MP run
- **Area:** reading

## Decision

A former MP has house
history and no current house. The warning now fires only when a required
property has no claims at all.

Also observed: Parliament's own record for Natalie Elphicke gives a membership end
date (30 May 2024, "Dissolution") and, in the same object, "Current Member". Both
are stored; the engine reads them as a transition (sitting, then former from the
end date), which is the correct reading.
