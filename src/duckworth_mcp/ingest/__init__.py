"""Data ingestion pipeline: download Cricsheet → parse → load into DuckDB."""

from duckworth_mcp.ingest.loader import run_enrich, run_ingest, run_update

__all__ = ["run_enrich", "run_ingest", "run_update"]
