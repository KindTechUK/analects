# D31d — The same claim from the same event is stored once

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** writes

## Decision

Staging a claim that matches a live claim on the same entity — same property,
value, kind, method, time range and event — returns the existing claim with
`reused=True` instead of inserting a second. Relations go through the same check,
and an open deferred item with identical text is reused rather than raised again.

## Why

Slice 0 made event reuse automatic, which was described as giving "same value,
same source → do nothing". It does not: the event is reused, and a second
identical claim is then written citing it.

Nobody noticed until an import ran twice and added 139 duplicate relations and a
second copy of every open question. Re-running an importer is normal — it is how
a dataset is refreshed — so it has to be a no-op where nothing has changed.

This is not deduplication by value. A different source saying the same thing is
corroboration and is stored; only the same source saying it again is nothing new.
