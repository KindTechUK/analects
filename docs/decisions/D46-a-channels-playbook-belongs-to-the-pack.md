# D46 — A channel's playbook belongs to the pack, and may apply only somewhere

- **Status:** Accepted — amended by D55 (what runs learn about a channel is kept with it, after the pack's playbook)
- **Date:** 2026-09-22
- **Origin:** slice 19, after two real sweeps
- **Area:** schema

## Decision

A pack's `discovery:` template grows the operational knowledge of the channel, not just its name:

| Field | Holds |
| --- | --- |
| `how` | the one-line summary, as before |
| `playbook` | how to actually work it: endpoints, what to list, what to return |
| `traps` | what goes wrong, learned rather than guessed |
| `evidence` | what counts as evidence here, as opposed to a pointer |
| `applies_when` | a `parse_where` clause: instantiate the channel only while a member or an open candidate matches |

`kg scope channel from-pack` returns what it added **and what it skipped, with the reason** — no anchor, or nothing matching `applies_when`.

## Why

The machinery of slice 18 is generic, but the first two sweeps were run by hand-written prompts, and what those prompts knew stayed in them:

- Texas building projects are filed under single-purpose companies named `<site> DC<n>, LLC`, so searching the developer's name finds almost nothing. That one fact turned a search that found 3 filings into one that found 34.
- A grid operator publishes large-load data aggregated by rule: no names, no per-project MW. The channel's premise was wrong, and its cadence should be quarterly.
- Trackers point and never prove; several block automated reads.
- Local press must be searched by county, not by company. A newsroom must be listed post by post.

None of that is about one company: it is true of every developer of this type. The pack is where it belongs, and a playbook is cheap to correct when a sweep learns something new.

`applies_when` exists because the templates are jurisdictional. A Texas register is not a channel for a scope whose members are in Alberta and Norway, and offering it there is worse than useless: it makes a sweep look incomplete when it is not. A candidate's fields count too, so a register becomes live as soon as something might be there.

## Consequences

- Playbooks are prose, and they go stale. The skill tells a researcher to add what they learned to the channel rather than to their own notes.
- Non-US equivalents (Alberta's AUC, UK planning portals) are additions to the pack, not engine work.
