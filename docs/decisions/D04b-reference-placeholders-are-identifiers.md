# D4b — Reference placeholders are identifiers

- **Status:** Accepted — amended by D31b (a reference is only read in a reference position)
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** writes

## Decision

`$name` in an ops batch is a
reference; `$3.4bn` is money. A reference matches `\$[A-Za-z_][A-Za-z0-9_]*`.

## Why

Found by a golden session where a capex value was swallowed by the
placeholder syntax. The same rule governs `write --ops` in slice 5.
