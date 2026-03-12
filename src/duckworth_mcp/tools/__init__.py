"""MCP tool modules for the cricket knowledge server.

Each submodule creates its own FastMCP sub-server and registers tools via
the ``@tool_server.tool`` decorator. The main server composes these into a
single unified tool namespace.
"""
