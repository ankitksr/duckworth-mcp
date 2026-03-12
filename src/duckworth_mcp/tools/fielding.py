"""Fielding statistics derived from delivery-level dismissal data."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

fielding_tools = FastMCP("fielding-tools")


@fielding_tools.tool()
def get_fielding_stats(
    player_name: Annotated[str | None, "Filter: fielder name (partial match)"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> dict[str, Any]:
    """Who are the best fielders? Catches, stumpings, and run outs per player.

    Aggregates fielding contributions from delivery-level data. Each dismissal
    where a fielder is credited (caught, stumped, run out) counts toward their
    tally. Filter by player, team, format, or time period.
    """
    f = build_match_filters(
        MatchFilters(
            match_type=match_type,
            gender=gender,
            team=team,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    # wicket_fielders is a text field; each delivery has at most a few fielders
    # We unnest comma-separated fielder names to credit each one
    player_filter = ""
    player_params: list[Any] = []
    if player_name:
        player_filter = "AND p.name ILIKE ?"
        player_params = [f"%{player_name}%"]

    rows = query(
        f"""
        WITH fielding_events AS (
            SELECT
                d.match_id,
                d.wicket_kind,
                TRIM(fielder.name) AS fielder_name
            FROM deliveries d
            JOIN matches m ON m.id = d.match_id
            , LATERAL (
                SELECT UNNEST(string_split(d.wicket_fielders, ',')) AS name
            ) fielder
            WHERE d.wicket_fielders IS NOT NULL
              AND d.wicket_fielders != ''
              {f.and_clause}
        ),
        matched AS (
            SELECT
                fe.fielder_name,
                p.id AS player_id,
                p.name,
                p.country,
                fe.wicket_kind,
                fe.match_id
            FROM fielding_events fe
            JOIN players p ON p.name = fe.fielder_name
            WHERE 1=1 {player_filter}
        )
        SELECT
            name,
            country,
            COUNT(DISTINCT match_id) AS matches,
            COUNT(*) AS total_dismissals,
            SUM(CASE WHEN wicket_kind = 'caught' THEN 1 ELSE 0 END) AS catches,
            SUM(CASE WHEN wicket_kind = 'stumped' THEN 1 ELSE 0 END) AS stumpings,
            SUM(CASE WHEN wicket_kind = 'run out' THEN 1 ELSE 0 END) AS run_outs,
            SUM(CASE WHEN wicket_kind NOT IN ('caught', 'stumped', 'run out') THEN 1 ELSE 0 END) AS other
        FROM matched
        GROUP BY player_id, name, country
        ORDER BY total_dismissals DESC
        LIMIT ?
        """,
        [*f.params, *player_params, limit],
    )

    if not rows:
        msg = "No fielding data found"
        if player_name:
            msg += f" for '{player_name}'"
        return {"error": msg}

    return {"fielding_stats": rows}
