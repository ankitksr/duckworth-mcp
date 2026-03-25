"""Bowling records and leaderboard queries."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

bowling_tools = FastMCP("bowling-tools")

type RecordType = Literal[
    "most_wickets",
    "best_average",
    "best_economy",
    "best_strike_rate",
    "most_five_wicket_hauls",
    "best_bowling_innings",
]


@bowling_tools.tool()
def get_bowling_records(
    record_type: Annotated[RecordType, "Which bowling leaderboard to query"],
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
    """Who tops the bowling charts? Leaderboards for wickets, averages, economy, and more.

    Supports six record types: most_wickets, best_average, best_economy,
    best_strike_rate, most_five_wicket_hauls, best_bowling_innings. Applies a
    minimum-innings qualification filter (except best_bowling_innings which
    shows single-innings performances).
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

    # best_bowling_innings is a per-innings query, not aggregated
    if record_type == "best_bowling_innings":
        rows = query(
            f"""
            SELECT
                p.name,
                p.country,
                bw.wickets,
                bw.runs_conceded,
                CONCAT(bw.wickets::VARCHAR, '/', bw.runs_conceded::VARCHAR) AS figures,
                bw.overs,
                bw.maidens,
                m.start_date,
                m.team1,
                m.team2,
                m.venue,
                m.match_type
            FROM bowling_scorecard bw
            JOIN matches m ON m.id = bw.match_id
            JOIN players p ON p.id = bw.player_id
            WHERE 1=1 {f.and_clause}
            ORDER BY bw.wickets DESC, bw.runs_conceded ASC
            LIMIT ?
            """,
            [*f.params, limit],
        )
        return {"record_type": record_type, "records": rows}

    # Aggregated leaderboard
    base_cte = f"""
    WITH agg AS (
        SELECT
            bw.player_id,
            p.name,
            p.country,
            COUNT(*) AS innings,
            COUNT(DISTINCT bw.match_id) AS matches,
            ROUND(SUM(bw.overs)::DOUBLE, 1) AS overs,
            SUM(bw.maidens) AS maidens,
            SUM(bw.runs_conceded) AS runs,
            SUM(bw.wickets) AS wickets,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10)) / 6.0, 0), 2) AS economy,
            ROUND(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10))::DOUBLE / NULLIF(SUM(bw.wickets), 0), 1) AS strike_rate,
            SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        JOIN players p ON p.id = bw.player_id
        WHERE 1=1 {f.and_clause}
        GROUP BY bw.player_id, p.name, p.country
        HAVING COUNT(*) >= ?
    )
    """

    order_map: dict[str, str] = {
        "most_wickets": "wickets DESC",
        "best_average": "average ASC NULLS LAST",
        "best_economy": "economy ASC NULLS LAST",
        "best_strike_rate": "strike_rate ASC NULLS LAST",
        "most_five_wicket_hauls": "five_wicket_hauls DESC",
    }

    order_by = order_map[record_type]
    sql = f"""
    {base_cte}
    SELECT
        name,
        country,
        matches,
        innings,
        overs,
        maidens,
        runs,
        wickets,
        average,
        economy,
        strike_rate,
        five_wicket_hauls
    FROM agg
    ORDER BY {order_by}
    LIMIT ?
    """

    rows = query(sql, [*f.params, min_innings, limit])
    return {"record_type": record_type, "min_innings": min_innings, "records": rows}
