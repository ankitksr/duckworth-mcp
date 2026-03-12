"""Milestone tracking: match milestones and player milestone timelines."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

milestone_tools = FastMCP("milestone-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None = None,
    gender: str | None = None,
    team: str | None = None,
    season: str | None = None,
    event_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> MatchFilters:
    return MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )


def _resolve_player_id(player_name: str) -> dict[str, Any] | None:
    row = query_one("SELECT id, name FROM players WHERE name ILIKE ?", [player_name])
    if row:
        return row
    rows = query(
        "SELECT id, name FROM players WHERE name ILIKE ? ORDER BY name LIMIT 1",
        [f"%{player_name}%"],
    )
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@milestone_tools.tool()
def get_match_milestones(
    match_id: Annotated[str | None, "Filter to milestones from a specific match"] = None,
    player_name: Annotated[str | None, "Filter to milestones by a specific player"] = None,
    milestone_type: Annotated[
        str | None, "Filter by milestone type (e.g. century, fifty, five_wicket_haul)"
    ] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict[str, Any]]:
    """What milestones were achieved? List career milestones reached in matches.

    Returns player name, milestone type, value, career count, and match context.
    Filter by specific match, player, milestone type, or standard match filters.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            team=team,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    extra_clauses: list[str] = []
    extra_params: list[Any] = []

    if match_id:
        extra_clauses.append("ml.match_id = ?")
        extra_params.append(match_id)

    if player_name:
        player = _resolve_player_id(player_name)
        if not player:
            return [{"error": f"Player '{player_name}' not found"}]
        extra_clauses.append("ml.player_id = ?")
        extra_params.append(player["id"])

    if milestone_type:
        extra_clauses.append("ml.milestone_type ILIKE ?")
        extra_params.append(f"%{milestone_type}%")

    extra_where = ""
    if extra_clauses:
        extra_where = "AND " + " AND ".join(extra_clauses)

    rows = query(
        f"""
        SELECT
            p.name AS player,
            p.country,
            ml.milestone_type,
            ml.value,
            ml.career_count,
            m.id AS match_id,
            m.start_date,
            m.venue,
            m.team1,
            m.team2,
            m.event_name AS series
        FROM milestones ml
        JOIN matches m ON m.id = ml.match_id
        JOIN players p ON p.id = ml.player_id
        WHERE 1=1 {f.and_clause} {extra_where}
        ORDER BY m.start_date DESC, ml.milestone_type
        LIMIT ?
        """,
        [*f.params, *extra_params, limit],
    )
    if not rows:
        return [{"info": "No milestones found matching the given criteria"}]
    return rows


@milestone_tools.tool()
def get_milestone_timeline(
    player_name: Annotated[str, "Player name (or partial match)"],
    milestone_type: Annotated[
        Literal["century", "fifty", "five_wicket_haul", "double_century"],
        "Type of milestone to track chronologically",
    ],
) -> dict[str, Any]:
    """When did a player reach each milestone? Chronological progression of a player's milestones.

    Shows every instance of the given milestone type in order, with career count
    progression, opponent, venue, and date.
    """
    player = _resolve_player_id(player_name)
    if not player:
        return {"error": f"Player '{player_name}' not found"}

    pid = player["id"]

    rows = query(
        """
        SELECT
            ml.career_count,
            ml.value,
            ml.milestone_type,
            m.start_date,
            m.venue,
            m.city,
            m.team1,
            m.team2,
            m.match_type,
            m.event_name AS series
        FROM milestones ml
        JOIN matches m ON m.id = ml.match_id
        WHERE ml.player_id = ?
          AND ml.milestone_type ILIKE ?
        ORDER BY m.start_date, ml.career_count
        """,
        [pid, f"%{milestone_type}%"],
    )

    if not rows:
        return {
            "player": player["name"],
            "milestone_type": milestone_type,
            "info": f"No {milestone_type} milestones found",
        }

    return {
        "player": player["name"],
        "milestone_type": milestone_type,
        "total_count": len(rows),
        "timeline": rows,
    }
