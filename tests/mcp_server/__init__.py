"""Tests for `openlaw.mcp`.

**Deliberately not named `tests/mcp/`.** `tests/` is not itself a package, so
a directory called `mcp` with an `__init__.py` becomes importable as the
top-level module `mcp` and shadows the installed MCP SDK -- every import of
`mcp.server.mcpserver` then fails with `ModuleNotFoundError`, in the test
suite only, which is a confusing way to spend an afternoon.
"""
