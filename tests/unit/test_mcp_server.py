"""The MCP server must actually build and expose real tool schemas.

Handler tests alone missed two failures that only appeared when the server ran:
the SDK v2 rename (FastMCP -> MCPServer), and a `**kwargs` tool signature the SDK
refuses. This builds the server the way `analects mcp` does.
"""

from __future__ import annotations

import pytest

from analects.mcp.server import (build_server, handle_read,
                           handle_write)

TOOLS = {"read", "write", "review", "check"}


@pytest.fixture(scope="module")
def server():
    pytest.importorskip("mcp", reason="the MCP SDK is required to build the server")
    return build_server()


def test_server_builds_and_exposes_the_four_tools(server):
    import anyio
    tools = anyio.run(server.list_tools)
    assert {t.name for t in tools} == TOOLS


def test_tools_declare_real_parameters(server):
    import anyio
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    write_params = set(tools["write"].input_schema["properties"])
    assert {"op", "source", "locator", "quote", "from_event", "fields"} <= write_params
    assert "kwargs" not in write_params and "_" not in write_params


def _handler_reads(function_name: str) -> set[str]:
    """Every `kw[...]`/`kw.get(...)` key one handler reads, from its source."""
    import ast
    import inspect

    from analects.mcp import server as module

    tree = ast.parse(inspect.getsource(module))
    handler = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == function_name)
    keys: set[str] = set()
    for node in ast.walk(handler):
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id == "kw"
                and isinstance(node.slice, ast.Constant)):
            keys.add(node.slice.value)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "kw"
                and node.args and isinstance(node.args[0], ast.Constant)):
            keys.add(node.args[0].value)
    return keys


def test_a_handler_argument_the_tool_does_not_declare_is_a_silent_no_op(server):
    """The slice-12 sweep caught `fetch` reaching the handler and never being
    declared on the tool, so every MCP fetch quietly did not fetch and the call
    still reported success — and no unit test could see it, because the handler
    was right and only the tool's signature was wrong.

    So this reads the handlers themselves rather than a list somebody maintains:
    whatever a handler takes out of `kw`, its tool has to offer. A list would
    have needed slice 13 to remember to add `to` and `max_degree` to it, which
    is exactly the kind of remembering that failed last time.
    """
    import anyio
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    for tool, handler in (("read", "handle_read"), ("write", "handle_write"),
                          ("check", "handle_check"), ("review", "handle_review")):
        declared = set(tools[tool].input_schema["properties"])
        missing = _handler_reads(handler) - declared
        assert not missing, f"{tool} reads {sorted(missing)} but does not declare it"


def test_from_event_is_accepted_as_well_as_from(store, schema, tmp_path, monkeypatch):
    """`from` is a Python keyword, so the tool parameter is `from_event`."""
    doc = "The site received planning approval in March."
    ev = handle_write("event", source="https://x.test/a", type="official_record",
                      locator="p.1", quote="received planning approval", text=doc)
    assert ev["ok"]
    en = handle_write("entity", type="data_center", from_event=ev["id"],
                      fields={"name": "Probe Site", "country": "US"},
                      rejected_candidates="none")
    assert en["ok"], en
    got = handle_read("get", entity=en["id"], include_staged=True)
    assert got["properties"]["name"]["value"]["value"] == "Probe Site"


def test_every_tool_is_built(surface=None):
    """Nothing is behind a "not built yet" message any more (slice 7)."""
    from analects.mcp.server import NOT_YET
    assert NOT_YET == {}


def test_a_parameter_the_tool_declares_reaches_its_handler():
    """The mirror of the test above: slice 33 declared `refresh` on the write
    tool and never passed it on, so `write(op="import", refresh=true)` read
    nothing again. Every parameter a tool takes must go into its dispatch."""
    import ast
    import inspect

    from analects.mcp import server as module
    tree = ast.parse(inspect.getsource(module.build_server))
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
               and n.name in {"read", "write", "review", "check"}):
        params = {a.arg for a in fn.args.args} - {"op"}
        call = next(n for n in ast.walk(fn) if isinstance(n, ast.Call)
                    and getattr(n.func, "id", None) == "_dispatch")
        passed = {k.arg for k in call.keywords}
        assert not params - passed, f"{fn.name} drops {sorted(params - passed)}"
