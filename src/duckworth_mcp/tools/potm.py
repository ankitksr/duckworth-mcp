"""Player of the Match leaderboard queries."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

potm_tools = FastMCP("potm-tools")


@potm_tools.tool()
def get_potm_leaderboard(
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team (player's team won)"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    min_awards: Annotated[int, "Minimum POTM awards for qualification"] = 1,
    limit: Annotated[int, "Number of results to return"] = 20,
) -> dict[str, Any]:
    """Who wins the most Player of the Match awards? Leaderboard ranked by total
    awards with breakdown by format and a list of recent award-winning matches.

    Filters by format, gender, team, opposition, tournament, and date range.
    Use min_awards to set a qualification threshold.
    """
    f = build_match_filters(
        MatchFilters(
            match_type=match_type,
            gender=gender,
            team=team,
            opposition=opposition,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    sql = f"""
    WITH potm_matches AS (
        SELECT
            m.id,
            m.player_of_match,
            m.player_of_match_id,
            m.match_type,
            m.start_date,
            m.team1,
            m.team2,
            m.outcome_winner,
            m.event_name,
            m.venue
        FROM matches m
        WHERE m.player_of_match IS NOT NULL
        {f.and_clause}
    ),
    awards AS (
        SELECT
            COALESCE(p.unique_name, p.name, pm.player_of_match) AS name,
            pm.player_of_match_id AS player_id,
            p.country,
            COUNT(*) AS total_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'Test') AS test_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'ODI') AS odi_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'ODM') AS odm_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'T20') AS t20_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'IT20') AS it20_awards,
            COUNT(*) FILTER (WHERE pm.match_type = 'MDM') AS mdm_awards,
            MAX(pm.start_date) AS last_award_date
        FROM potm_matches pm
        LEFT JOIN players p ON p.id = pm.player_of_match_id
        GROUP BY pm.player_of_match_id, COALESCE(p.unique_name, p.name, pm.player_of_match), p.country
        HAVING COUNT(*) >= ?
    ),
    recent AS (
        SELECT
            pm.player_of_match_id AS player_id,
            pm.start_date,
            pm.match_type,
            pm.team1,
            pm.team2,
            pm.venue,
            pm.event_name,
            ROW_NUMBER() OVER (PARTITION BY pm.player_of_match_id ORDER BY pm.start_date DESC) AS rn
        FROM potm_matches pm
    )
    SELECT
        a.name,
        a.player_id,
        a.country,
        a.total_awards,
        a.test_awards,
        a.odi_awards,
        a.odm_awards,
        a.t20_awards,
        a.it20_awards,
        a.mdm_awards,
        a.last_award_date,
        LIST({{
            'date': r.start_date,
            'match_type': r.match_type,
            'teams': r.team1 || ' vs ' || r.team2,
            'venue': r.venue,
            'event': r.event_name
        }} ORDER BY r.start_date DESC) FILTER (WHERE r.rn <= 5) AS recent_awards
    FROM awards a
    LEFT JOIN recent r ON r.player_id = a.player_id
    GROUP BY a.name, a.player_id, a.country, a.total_awards,
             a.test_awards, a.odi_awards, a.odm_awards,
             a.t20_awards, a.it20_awards, a.mdm_awards,
             a.last_award_date
    ORDER BY a.total_awards DESC, a.last_award_date DESC
    LIMIT ?
    """

    rows = query(sql, [*f.params, min_awards, limit])
    return {"min_awards": min_awards, "records": rows}
