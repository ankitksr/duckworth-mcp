"""Fielding statistics derived from delivery-level dismissal data."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

fielding_tools = FastMCP("fielding-tools")


@fielding_tools.tool()
def get_fielding_stats(
    player_name: Annotated[str | None, "Filter: fielder name (partial match)"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    venue: Annotated[str | None, "Filter: venue name (partial)"] = None,
    city: Annotated[str | None, "Filter: city name (partial)"] = None,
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
            opposition=opposition,
            venue=venue,
            city=city,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    # Use structured dismissal_fielders (JSON array of player IDs) from
    # batting_scorecard for reliable ID-based joins instead of name matching.
    player_filter = ""
    player_params: list[Any] = []
    if player_name:
        player_filter = "AND p.name ILIKE ?"
        player_params = [f"%{player_name}%"]

    rows = query(
        f"""
        WITH fielding_events AS (
            SELECT
                bs.match_id,
                bs.dismissal_kind,
                UNNEST(from_json(bs.dismissal_fielders, '["VARCHAR"]')) AS fielder_id
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            WHERE bs.dismissal_fielders IS NOT NULL
              {f.and_clause}
        )
        SELECT
            p.name,
            p.country,
            COUNT(DISTINCT fe.match_id) AS matches,
            COUNT(*) AS total_dismissals,
            SUM(CASE WHEN fe.dismissal_kind = 'caught' THEN 1 ELSE 0 END) AS catches,
            SUM(CASE WHEN fe.dismissal_kind = 'stumped' THEN 1 ELSE 0 END) AS stumpings,
            SUM(CASE WHEN fe.dismissal_kind = 'run out' THEN 1 ELSE 0 END) AS run_outs,
            SUM(CASE WHEN fe.dismissal_kind NOT IN ('caught', 'stumped', 'run out') THEN 1 ELSE 0 END) AS other
        FROM fielding_events fe
        JOIN players p ON p.id = fe.fielder_id
        WHERE 1=1 {player_filter}
        GROUP BY p.id, p.name, p.country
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
