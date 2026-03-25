"""Extras analysis — team-level extras breakdown from innings data."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

extras_tools = FastMCP("extras-tools")

type GroupByOption = Literal["team", "season", "match"]


@extras_tools.tool()
def get_extras_analysis(
    group_by: Annotated[GroupByOption, "How to group results: team, season, or match"] = "team",
    team: Annotated[str | None, "Filter: bowling team (team that conceded extras)"] = None,
    batting_team: Annotated[str | None, "Filter: batting team (team that benefited from extras)"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Number of results to return"] = 20,
) -> dict[str, Any]:
    """How many extras did a team concede? Breakdown by wides, no-balls, byes, leg-byes, and penalties.

    Group by team for overall leaderboards, by season for year-over-year trends,
    or by match to find the most extras conceded in a single innings.
    Extras are attributed to the bowling team (the team that conceded them).
    """
    f = build_match_filters(
        MatchFilters(
            match_type=match_type,
            gender=gender,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    # Additional filters specific to extras (not part of MatchFilters)
    extra_clauses = ""
    extra_params: list[Any] = []

    if team:
        extra_clauses += " AND i.bowling_team = ?"
        extra_params.append(team)
    if batting_team:
        extra_clauses += " AND i.batting_team = ?"
        extra_params.append(batting_team)

    base_where = f"WHERE i.super_over = false {f.and_clause}{extra_clauses}"

    if group_by == "team":
        sql = f"""
        SELECT
            i.bowling_team AS team,
            COUNT(*) AS innings,
            SUM(i.extras_total) AS total_extras,
            ROUND(SUM(i.extras_total)::DOUBLE / COUNT(*), 2) AS avg_extras_per_innings,
            SUM(i.extras_wides) AS wides,
            SUM(i.extras_noballs) AS noballs,
            SUM(i.extras_byes) AS byes,
            SUM(i.extras_legbyes) AS legbyes,
            SUM(i.extras_penalty) AS penalties,
            ROUND(
                SUM(i.extras_total)::DOUBLE
                / NULLIF(SUM(i.total_runs), 0) * 100, 2
            ) AS extras_pct_of_runs
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        {base_where}
        GROUP BY i.bowling_team
        ORDER BY total_extras DESC
        LIMIT ?
        """
    elif group_by == "season":
        sql = f"""
        SELECT
            m.season,
            COUNT(*) AS innings,
            SUM(i.extras_total) AS total_extras,
            ROUND(SUM(i.extras_total)::DOUBLE / COUNT(*), 2) AS avg_extras_per_innings,
            SUM(i.extras_wides) AS wides,
            SUM(i.extras_noballs) AS noballs,
            SUM(i.extras_byes) AS byes,
            SUM(i.extras_legbyes) AS legbyes,
            SUM(i.extras_penalty) AS penalties,
            ROUND(
                SUM(i.extras_total)::DOUBLE
                / NULLIF(SUM(i.total_runs), 0) * 100, 2
            ) AS extras_pct_of_runs
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        {base_where}
        GROUP BY m.season
        ORDER BY m.season DESC
        LIMIT ?
        """
    else:  # match
        sql = f"""
        SELECT
            i.match_id,
            m.start_date,
            m.match_type,
            m.season,
            m.venue,
            i.batting_team,
            i.bowling_team,
            i.innings_number,
            i.total_runs,
            i.extras_total,
            i.extras_wides AS wides,
            i.extras_noballs AS noballs,
            i.extras_byes AS byes,
            i.extras_legbyes AS legbyes,
            i.extras_penalty AS penalties,
            ROUND(
                i.extras_total::DOUBLE
                / NULLIF(i.total_runs, 0) * 100, 2
            ) AS extras_pct_of_runs
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        {base_where}
        ORDER BY i.extras_total DESC
        LIMIT ?
        """

    params = [*f.params, *extra_params, limit]
    rows = query(sql, params)
    return {"group_by": group_by, "records": rows}
