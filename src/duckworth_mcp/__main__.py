"""CLI entry point for duckworth-mcp server."""

import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Cricket analytics MCP server"
            " — ball-by-ball stats, records & insights powered by DuckDB"
        ),
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "sse"],
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="0.0.0.0", help="HTTP host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000)")
    parser.add_argument(
        "--db",
        default=None,
        help="Path to DuckDB database file (default: ./data/cricket.duckdb)",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["serve", "ingest", "update"],
        default="serve",
        help="Command to run (default: serve)",
    )
    args = parser.parse_args()

    if args.command == "ingest":
        from duckworth_mcp.ingest import run_ingest

        run_ingest(db_path=args.db)
        return

    if args.command == "update":
        from duckworth_mcp.ingest import run_update

        run_update(db_path=args.db)
        return

    from duckworth_mcp.server import mcp

    if args.db:
        import os

        os.environ["DUCKWORTH_MCP_DB"] = args.db

    mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
    sys.exit(0)
