"""`kg mcp` commands."""

from __future__ import annotations

import typer

cli_app = typer.Typer(no_args_is_help=True, help="MCP server for MCP clients.")


@cli_app.command("serve")
def serve(transport: str = typer.Option("stdio", help="stdio | sse")) -> None:
    """Serve the graph tools over MCP (stdio by default)."""
    from kg.mcp.server import build_server

    build_server().run(transport=transport)  # type: ignore[arg-type]
