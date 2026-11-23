# D14h — What needs verifying

- **Status:** Accepted — implements D14
- **Date:** 2026-09-18
- **Origin:** slice 3 build
- **Area:** reading

## Decision

The brief's verify section lists, for properties and relations alike:

- an unverified update (a newer value that does not qualify);
- a current value that is only the least bad (nothing qualifies);
- a current value whose quote was never checked against its source;
- two conflicting records of one event;
- a derived value whose input was rejected, or whose input's value has since been
  retracted — a retraction is a new claim, so this is found by looking for a later
  retraction of the input's value, not a flag on the input;
- a status that stepped backwards, or left a terminal status (D13, D13e).

## Why

Verify is the to-do list the supersede rule creates. The derived-input case was
first written to look for a retracted flag on the input claim itself, which can
never be set; the slice-3 test for it asserted something always true, and was
rewritten when that was noticed.
