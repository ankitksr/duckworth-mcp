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
_MEMORY_LIMIT_MB = 256

# Blocked statement patterns (defense-in-depth; connection is already read-only)
_BLOCKED_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|ATTACH|COPY|EXPORT|PRAGMA|INSTALL|LOAD|CALL|SET)\b",
    re.IGNORECASE,
)

# Pattern to match semicolons that are NOT inside single-quoted string literals.
# Splits on ; while respecting 'string' boundaries.
_SEMICOLON_OUTSIDE_STRINGS = re.compile(r"""'[^']*'|(?P<semi>;)""")

# Dangerous join patterns
_CROSS_JOIN_PATTERN = re.compile(r"\bCROSS\s+JOIN\b", re.IGNORECASE)


def _contains_multiple_statements(sql: str) -> bool:
    """Check if SQL contains multiple statements (semicolons outside string literals)."""
    for m in _SEMICOLON_OUTSIDE_STRINGS.finditer(sql):
        if m.group("semi"):
            # Found a semicolon outside a string — check if there's
            # meaningful content after it (not just whitespace).
            rest = sql[m.end() :].strip()
            if rest:
                return True
    return False


def _count_select_keywords(sql: str) -> int:
    """Count SELECT keywords outside of string literals (rough heuristic)."""
    # Remove string literals first to avoid false positives
    cleaned = re.sub(r"'[^']*'", "", sql)
    return len(re.findall(r"\bSELECT\b", cleaned, re.IGNORECASE))


def _count_union_all_branches(sql: str) -> int:
    """Count UNION ALL occurrences (branches = occurrences + 1)."""
    cleaned = re.sub(r"'[^']*'", "", sql)
    unions = len(re.findall(r"\bUNION\s+ALL\b", cleaned, re.IGNORECASE))
    return unions + 1 if unions else 0


def _validate_query_complexity(sql: str) -> str | None:
    """Return an error message if the query is too complex, or None if OK."""
    # CROSS JOIN check
    cleaned = re.sub(r"'[^']*'", "", sql)
    if _CROSS_JOIN_PATTERN.search(cleaned):
        return "CROSS JOIN is not allowed — cartesian products can cause resource exhaustion."

    # Subquery depth heuristic: more than 4 SELECTs implies 3+ nesting levels
    select_count = _count_select_keywords(sql)
    if select_count > 4:
        return (
            f"Query too complex: {select_count} SELECT clauses detected (max 4). Simplify by reducing subquery nesting."
        )

    # UNION ALL branch limit
    union_branches = _count_union_all_branches(sql)
    if union_branches > 3:
        return f"Too many UNION ALL branches ({union_branches}, max 3). Split into separate queries or reduce branches."

    return None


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

    Guardrails: queries are limited to 256 MB memory, 30 second timeout, no
    CROSS JOINs, max 4 SELECT clauses, max 3 UNION ALL branches, and single
    statements only.

    Available tables: players, matches, innings, deliveries, batting_scorecard,
    bowling_scorecard, partnerships, fall_of_wickets, milestones, drs_reviews,
    playing_xi, match_officials, series, venues.
    """
    sql_stripped = sql.strip().rstrip(";")

    # --- Statement count guard ---
    if _contains_multiple_statements(sql.strip()):
        return {"error": "Only a single SQL statement is allowed. Remove extra semicolons / statements."}

    # --- Blocked keywords ---
    if _BLOCKED_PATTERN.search(sql_stripped):
        return {"error": "Only SELECT/WITH queries are allowed. Write, DDL, and system operations are not permitted."}

    # --- Query complexity guard ---
    complexity_error = _validate_query_complexity(sql_stripped)
    if complexity_error:
        return {"error": complexity_error}

    effective_limit = min(max(1, limit), _MAX_ROWS)

    # Wrap in a subquery to enforce the row limit at the DuckDB engine level
    wrapped_sql = f"SELECT * FROM ({sql_stripped}) _q LIMIT {effective_limit}"

    conn = get_connection(read_only=True)
    try:
        # --- Per-query memory limit ---
        conn.execute(f"SET memory_limit = '{_MEMORY_LIMIT_MB}MB'")

        # Run query with a timeout — interrupt the connection if it takes too long
        query_result: dict[str, Any] = {}
        query_error: list[Exception] = []

        def _execute() -> None:
            try:
                result = conn.execute(wrapped_sql, params or [])
                columns = [desc[0] for desc in result.description]
                rows = [dict(zip(columns, row, strict=False)) for row in result.fetchall()]
                query_result.update(
                    {
                        "columns": columns,
                        "rows": rows,
                        "row_count": len(rows),
                        "truncated": len(rows) == effective_limit,
                    }
                )
            except Exception as exc:
                query_error.append(exc)

        thread = threading.Thread(target=_execute, daemon=True)
        thread.start()
        thread.join(timeout=_QUERY_TIMEOUT_SECONDS)

        if thread.is_alive():
            conn.interrupt()
            thread.join(timeout=2)
            return {
                "error": (
                    f"Query timed out after {_QUERY_TIMEOUT_SECONDS} seconds. "
                    "Try simplifying the query, adding filters, or reducing the data scope."
                ),
            }
        if query_error:
            return {"error": str(query_error[0])}
        return query_result
    except Exception as e:
        return {"error": str(e)}
    finally:
        conn.close()
