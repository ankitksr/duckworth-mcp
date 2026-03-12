"""Batting records and leaderboard queries."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

batting_tools = FastMCP("batting-tools")

type RecordType = Literal[
    "most_runs",
    "highest_score",
    "highest_average",
    "highest_strike_rate",
    "most_centuries",
    "most_fifties",
    "most_sixes",
    "most_fours",
    "most_ducks",
]


@batting_tools.tool()
def get_batting_records(
    record_type: Annotated[RecordType, "Which batting leaderboard to query"],
    min_innings: Annotated[int, "Minimum innings qualification"] = 10,
    limit: Annotated[int, "Number of results to return"] = 20,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    venue: Annotated[str | None, "Filter: venue (partial)"] = None,
    city: Annotated[str | None, "Filter: city (partial)"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict[str, Any]:
    """Who tops the batting charts? Leaderboards for runs, averages, centuries, and more.

    Supports nine record types: most_runs, highest_score, highest_average,
    highest_strike_rate, most_centuries, most_fifties, most_sixes, most_fours,
    most_ducks. Applies a minimum-innings qualification filter.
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

    # CTE aggregates per player
    base_cte = f"""
    WITH agg AS (
        SELECT
            bs.player_id,
            p.name,
            p.country,
            COUNT(*) AS innings,
            COUNT(DISTINCT bs.match_id) AS matches,
            SUM(bs.runs) AS runs,
            SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END) AS not_outs,
            MAX(bs.runs) AS high_score,
            SUM(bs.balls_faced) AS balls_faced,
            SUM(bs.fours) AS fours,
            SUM(bs.sixes) AS sixes,
            SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS centuries,
            SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties,
            SUM(CASE WHEN bs.runs = 0 AND NOT bs.not_out THEN 1 ELSE 0 END) AS ducks,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(SUM(bs.balls_faced), 0) * 100, 2) AS strike_rate
        FROM batting_scorecard bs
        JOIN matches m ON m.id = bs.match_id
        JOIN players p ON p.id = bs.player_id
        WHERE 1=1 {f.and_clause}
        GROUP BY bs.player_id, p.name, p.country
        HAVING COUNT(*) >= ?
    )
    """

    order_map: dict[str, str] = {
        "most_runs": "runs DESC",
        "highest_score": "high_score DESC",
        "highest_average": "average DESC NULLS LAST",
        "highest_strike_rate": "strike_rate DESC NULLS LAST",
        "most_centuries": "centuries DESC",
        "most_fifties": "fifties DESC",
        "most_sixes": "sixes DESC",
        "most_fours": "fours DESC",
        "most_ducks": "ducks DESC",
    }

    order_by = order_map[record_type]
    sql = f"""
    {base_cte}
    SELECT
        name,
        country,
        matches,
        innings,
        runs,
        high_score,
        average,
        strike_rate,
        centuries,
        fifties,
        fours,
        sixes,
        ducks,
        not_outs
    FROM agg
    ORDER BY {order_by}
    LIMIT ?
    """

    rows = query(sql, [*f.params, min_innings, limit])
    return {"record_type": record_type, "min_innings": min_innings, "records": rows}
