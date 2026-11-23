# D2 — Local-first, single user, storage behind a repository interface

- **Status:** Accepted — amended by D51 (the claude.ai path it deferred arrives as a hosted peer over HTTP)
- **Date:** 2026-09-17
- **Origin:** design interview
- **Area:** foundations

## Decision

SQLite,
CLI primary, MCP over stdio for Claude Code and Claude Desktop.

## Why

The thing
to prove is the research loop, not hosting; claude.ai needs a remote MCP server,
which becomes its own late slice rather than a rewrite.
