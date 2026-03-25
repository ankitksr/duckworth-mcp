"""Read-only SQL query tool for ad-hoc data extraction."""

from __future__ import annotations

import re
import threading
from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import get_connection

query_tools = FastMCP("query-tools")

_MAX_ROWS = 500
_QUERY_TIMEOUT_SECONDS = 30

# Blocked statement patterns (defense-in-depth; connection is already read-only)
_BLOCKED_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|ATTACH|COPY|EXPORT|PRAGMA|INSTALL|LOAD|CALL|SET)\b",
    re.IGNORECASE,
)


@query_tools.tool()
def run_query(
    sql: Annotated[str, "Read-only SQL query to execute against the cricket database"],
    params: Annotated[list[str] | None, "Optional parameterized values"] = None,
    limit: Annotated[int, "Maximum rows to return (ceiling: 500)"] = 100,
) -> dict[str, Any]:
    """Run a custom read-only SQL query against the cricket database.

    Use this for bulk data extraction or queries not covered by pre-built tools.
    The connection is read-only; write statements are rejected. Results are
    capped at 500 rows. Use parameterized queries with ? placeholders.

    Available tables: players, matches, innings, deliveries, batting_scorecard,
    bowling_scorecard, partnerships, fall_of_wickets, milestones, drs_reviews,
    playing_xi, match_officials, series, eras, venues.
    """
    sql_stripped = sql.strip().rstrip(";")

    if _BLOCKED_PATTERN.search(sql_stripped):
        return {"error": "Only SELECT/WITH queries are allowed. Write, DDL, and system operations are not permitted."}

    effective_limit = min(max(1, limit), _MAX_ROWS)

    # Wrap in a subquery to enforce the row limit
    wrapped_sql = f"SELECT * FROM ({sql_stripped}) _q LIMIT {effective_limit}"

    conn = get_connection(read_only=True)
    try:
        # Run query with a timeout — interrupt the connection if it takes too long
        query_result: dict[str, Any] = {}
        query_error: list[Exception] = []

        def _execute() -> None:
            try:
                result = conn.execute(wrapped_sql, params or [])
                columns = [desc[0] for desc in result.description]
                rows = [dict(zip(columns, row, strict=False)) for row in result.fetchall()]
                query_result.update({
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "truncated": len(rows) == effective_limit,
                })
            except Exception as exc:
                query_error.append(exc)

        thread = threading.Thread(target=_execute, daemon=True)
        thread.start()
        thread.join(timeout=_QUERY_TIMEOUT_SECONDS)

        if thread.is_alive():
            conn.interrupt()
            thread.join(timeout=2)
            return {"error": f"Query timed out after {_QUERY_TIMEOUT_SECONDS} seconds."}
        if query_error:
            return {"error": str(query_error[0])}
        return query_result
    except Exception as e:
        return {"error": str(e)}
    finally:
        conn.close()
