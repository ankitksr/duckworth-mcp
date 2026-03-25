"""Match officials retrieval."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query

officials_tools = FastMCP("officials-tools")


@officials_tools.tool()
def get_match_officials(
    match_id: Annotated[str, "The match ID"],
) -> dict[str, Any]:
    """Who officiated a match? Get umpires, TV umpires, reserve umpires,
    and match referee."""
    rows = query(
        """
        SELECT name, role
        FROM match_officials
        WHERE match_id = ?
        ORDER BY role, name
        """,
        [match_id],
    )

    if not rows:
        return {"error": f"No officials found for match '{match_id}'"}

    # Group by role
    by_role: dict[str, list[str]] = {}
    for row in rows:
        by_role.setdefault(row["role"], []).append(row["name"])

    return {"match_id": match_id, "officials": by_role}
