"""Venue statistics tools.

Who has the best record at a venue? What are the average scores?
Is it a batting or bowling ground? What is the bat-first win percentage?
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

venue_tools = FastMCP("venue-tools")


@venue_tools.tool()
def get_venue_stats(
    venue: Annotated[str | None, "Filter: venue name (partial match)"] = None,
    city: Annotated[str | None, "Filter: city name (partial match)"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 10,
) -> list[dict]:
    """What are the average scores at a venue? Is it a batting or bowling track?
    What is the bat-first win percentage? Highest and lowest totals?"""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        venue=venue,
        city=city,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    sql = f"""
    WITH venue_matches AS (
        SELECT m.id, m.venue, m.city, m.outcome_winner, m.toss_winner, m.toss_decision
        FROM matches m
        {filt.where}
    ),
    venue_innings AS (
        SELECT
            vm.venue,
            vm.city,
            vm.id AS match_id,
            vm.outcome_winner,
            vm.toss_winner,
            vm.toss_decision,
            i.innings_number,
            i.total_runs,
            i.total_wickets,
            i.total_overs,
            i.batting_team,
            i.super_over
        FROM venue_matches vm
        JOIN innings i ON i.match_id = vm.id
        WHERE i.super_over = FALSE
    )
    SELECT
        venue,
        city,
        COUNT(DISTINCT match_id) AS matches_played,
        ROUND(AVG(total_runs) FILTER (WHERE innings_number = 1), 1) AS avg_first_innings_score,
        ROUND(AVG(total_runs) FILTER (WHERE innings_number = 2), 1) AS avg_second_innings_score,
        MAX(total_runs) AS highest_total,
        MIN(total_runs) FILTER (WHERE total_wickets IS NOT NULL) AS lowest_total,
        ROUND(AVG(total_runs / NULLIF(total_overs, 0)), 2) AS avg_run_rate,
        ROUND(
            100.0 * COUNT(DISTINCT match_id) FILTER (
                WHERE innings_number = 1
                  AND batting_team = outcome_winner
            )
            / NULLIF(COUNT(DISTINCT match_id) FILTER (WHERE outcome_winner IS NOT NULL), 0),
            1
        ) AS bat_first_win_pct,
        ROUND(
            100.0 * COUNT(DISTINCT match_id) FILTER (
                WHERE innings_number = 2
                  AND batting_team = outcome_winner
            )
            / NULLIF(COUNT(DISTINCT match_id) FILTER (WHERE outcome_winner IS NOT NULL), 0),
            1
        ) AS chase_win_pct,
        ROUND(AVG(total_wickets), 1) AS avg_wickets_per_innings
    FROM venue_innings
    GROUP BY venue, city
    HAVING COUNT(DISTINCT match_id) >= 1
    ORDER BY matches_played DESC
    LIMIT ?
    """
    params = [*filt.params, limit]
    rows = query(sql, params)

    if not rows:
        return [{"info": "No venue data found for the given filters."}]

    return rows
