# D26c — A golden session is not enough on its own

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** build

## Decision

The slice 0 golden session
drives the MCP *handlers*, which left two failures invisible until the server was
actually started: the v2 rename, and a `**kwargs` tool signature. Each slice
therefore also runs `tests/unit/test_mcp_server.py`, which builds the server the
way `kg mcp` does and inspects the tool schemas.
