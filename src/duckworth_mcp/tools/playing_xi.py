"""Playing XI retrieval for a specific match."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query

playing_xi_tools = FastMCP("playing-xi-tools")


@playing_xi_tools.tool()
def get_playing_xi(
    match_id: Annotated[str, "The match ID"],
) -> dict[str, Any]:
    """Who played in a match? Get the full playing XI for both teams with
    captain/keeper flags, batting position, and player details."""
    rows = query(
        """
        SELECT
            xi.team,
            xi.batting_position,
            xi.is_captain,
            xi.is_keeper,
            p.id AS player_id,
            p.name,
            p.batting_hand,
            p.bowling_style,
            p.playing_role,
            p.country
        FROM playing_xi xi
        JOIN players p ON p.id = xi.player_id
        WHERE xi.match_id = ?
        ORDER BY xi.team, xi.batting_position
        """,
        [match_id],
    )

    if not rows:
        return {"error": f"No playing XI found for match '{match_id}'"}

    # Group by team
    teams: dict[str, list[dict]] = {}
    for row in rows:
        team = row.pop("team")
        teams.setdefault(team, []).append(row)

    return {"match_id": match_id, "teams": teams}
