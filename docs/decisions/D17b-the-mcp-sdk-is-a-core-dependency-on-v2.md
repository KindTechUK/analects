# D17b — The MCP SDK is a core dependency, on v2

- **Status:** Accepted
- **Date:** 2026-09-18
- **Origin:** slice 0 build
- **Area:** surfaces

## Decision

The SDK is v2, where
`FastMCP` became `MCPServer` and transport arguments moved to `run()`;
`build_server()` prefers v2 and falls back to v1. Tools declare their parameters
explicitly rather than taking `**kwargs`, because the SDK refuses such signatures
and because the agent should see a real schema.

## Why

Every slice's definition of done requires the MCP op to work, so an
install where it cannot run is not a working install.
