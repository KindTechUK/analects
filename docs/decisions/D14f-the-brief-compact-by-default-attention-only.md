# D14f — The brief: compact by default, attention only

- **Status:** Accepted — amends D14
- **Date:** 2026-09-18
- **Origin:** slice 3 build
- **Area:** reading

## Decision

`kg brief <entity>` prints a header (name, type, id, external ids), the current
status and when it began, the compiled truth, then only the sections that have
something in them — verify, contested, stale, rumours, a **one-line relation
summary**, deferred, questions, pending. An entity with nothing to report briefs
in four lines ending "nothing needs attention." Each section shows at most five
items; the whole brief is cut near 400 tokens with a pointer to `--full`.

`--full` adds every current value, the status timeline and the entity timeline;
`--since D` limits the timeline to a period. `--props` narrows every section to
the properties a sweep is about. MCP returns both the structured brief and the
rendered text.

## Why

The brief is read at the start of every session, so its cost is paid every time.
D14 left open how relations fit in ~400 tokens; the answer is not to rank them
but to summarise them in one line (`operator Crusoe · tenant Oracle, OpenAI +1`),
with disputes about a relation surfacing in verify and contested like any other
value.
