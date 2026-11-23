# D31f — An observation holds until the next observation of the same thing

- **Status:** Accepted
- **Date:** 2026-09-21
- **Origin:** slice 5 build
- **Area:** time

## Decision

An importer reading a sequence of dated observations closes each one at the date
of the next: `valid_from` this row's date, `valid_to` the next row's. Only the
last observation is left open-ended.

## Why

Left open-ended, every observation of a site overlapped every later one, and the
first read of an imported site showed *every property contested* — the site
disputing each of its own figures with its own earlier self. Power was not
genuinely in dispute; we had simply never said when 239 MW stopped being true.

The importer is the only place that knows: it has the whole sequence in front of
it, and the engine does not. Closing the range there makes `--as-of` answer
correctly and the dispute machinery go quiet, without any change to the engine.
