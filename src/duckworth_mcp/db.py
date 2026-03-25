"""DuckDB connection management and query helpers."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import duckdb

DEFAULT_DB_PATH = Path("data/cricket.duckdb")
SCHEMA_PATH = Path(__file__).parent / "ingest" / "schema.sql"
INDEXES_PATH = Path(__file__).parent / "ingest" / "indexes.sql"


def get_db_path() -> Path:
    return Path(os.environ.get("DUCKWORTH_MCP_DB", DEFAULT_DB_PATH))


def get_connection(*, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    path = get_db_path()
    return duckdb.connect(str(path), read_only=read_only)


def init_db() -> None:
    """Create schema if database doesn't exist yet."""
    path = get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path), read_only=False)
    try:
        conn.execute(SCHEMA_PATH.read_text())
    finally:
        conn.close()


def create_indexes(conn: duckdb.DuckDBPyConnection) -> None:
    """Create analytical indexes — call after bulk data loading."""
    conn.execute(INDEXES_PATH.read_text())


def query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    """Execute a read query and return results as list of dicts."""
    conn = get_connection(read_only=True)
    try:
        result = conn.execute(sql, params or [])
        columns = [desc[0] for desc in result.description]
        return [dict(zip(columns, row, strict=False)) for row in result.fetchall()]
    finally:
        conn.close()


def execute(sql: str, params: list[Any] | None = None) -> None:
    """Execute a write statement."""
    conn = get_connection(read_only=False)
    try:
        conn.execute(sql, params or [])
    finally:
        conn.close()


def query_one(sql: str, params: list[Any] | None = None) -> dict[str, Any] | None:
    """Execute a query and return the first row or None."""
    rows = query(sql, params)
    return rows[0] if rows else None


def query_scalar(sql: str, params: list[Any] | None = None) -> Any:
    """Execute a query and return a single scalar value."""
    row = query_one(sql, params)
    if row is None:
        return None
    return next(iter(row.values()))


@asynccontextmanager
async def db_lifespan(server):
    """FastMCP lifespan: ensure DB is initialized."""
    path = get_db_path()
    if not path.exists():
        init_db()
    yield {"db_path": str(path)}
