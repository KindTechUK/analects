# Analects

**A research knowledge graph where every value cites a source.**

Analects is for research that has to stand up: who is building which data centre, which
company is behind it, how a representative voted, what a register says today and
what it said last month. You — and the agents working for you — record what you
find as claims about entities. Every claim cites an event: a document, a locator,
and the exact words, checked against a saved copy of the page. Nothing is written
from memory, and nothing is overwritten: a new value supersedes an old one, or
contests it, and the history stays.

## The six rules

1. **Every value cites an event** — a source, a locator and a verbatim quote.
2. **The quote must be in the text** Analects saved of the source, or the write is refused.
3. **Nothing is overwritten.** A newer claim supersedes or contests; a withdrawal is
   a retraction claim. The past stays readable (`analects get --as-of`).
4. **A name is not an identity.** Mentions are resolved against what is held, and a
   match the resolver is unsure of is a question for a person.
5. **Writes are staged** into a changeset and merged under your policy.
6. **Synthesis is labelled.** A compiled summary is inference, never evidence.

The [design](reference/design.md) has the full version.

## What it does

- **Research memory for an agent.** `analects brief` says what is known, unverified,
  contested, stale or missing; the agent researches that, and writes back through
  the same rules. Works with Claude Code (CLI and a skill), Claude Desktop and
  claude.ai (MCP), and any MCP client.
- **Public sources, imported.** Planning portals and appeals in Scotland, England
  and Wales; the UK Parliament and the Scottish Parliament; Companies House; the
  GB grid queue; Epoch AI's data centres — each read politely, each value quoted.
- **Whole populations.** A scope defines who belongs; sweeps find the ones you do
  not hold yet; gaps are found by rule across a set; outside lists are checked
  for how much of them you hold.
- **Shared and published.** A dataset is a git log of signed bundles that anyone
  can rebuild; a scope can be published as a static site; a hosted peer lets people
  sign in and work on it together.

## Data products built with it

- **UK data centres** — proposals in Scotland, England and Wales: applications,
  deadlines, decisions and appeals, who is behind each company and, in Scotland so
  far, how their representatives voted.
- **UK politicians** — MPs and MSPs, their interests, their votes and their words.
- **US data centres** — from Epoch AI's dataset and research.

## Start

- [Install](getting-started/install.md) → [configure](getting-started/configure.md)
  → [your first research run](getting-started/first-research-run.md).
- Connect it to your agent: [MCP clients](guides/connect-mcp.md).
- Every command: the [CLI reference](reference/cli.md).
