"""CLI entry point for duckworth-mcp server."""

import argparse
import contextlib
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
        "--csv",
        default=None,
        help="Path to player_meta.csv for enrichment (downloads if omitted)",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["serve", "ingest", "update", "enrich"],
        default="serve",
        help="Command to run (default: serve)",
    )
    args = parser.parse_args()

    if args.command in ("ingest", "update", "enrich"):
        import logging

        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)-5s %(message)s",
            datefmt="%H:%M:%S",
        )

        if args.command == "ingest":
            from duckworth_mcp.ingest import run_ingest

            run_ingest(db_path=args.db)
        elif args.command == "update":
            from duckworth_mcp.ingest import run_update

            run_update(db_path=args.db)
        else:
            from duckworth_mcp.ingest import run_enrich

            run_enrich(db_path=args.db, csv_path=args.csv)
        return

    from duckworth_mcp.server import mcp

    if args.db:
        import os

        os.environ["DUCKWORTH_MCP_DB"] = args.db

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        main()
    sys.exit(0)
