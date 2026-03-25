"""Chase analysis tools: team chase records and individual chase heroes."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

chase_tools = FastMCP("chase-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None = None,
    gender: str | None = None,
    team: str | None = None,
    venue: str | None = None,
    city: str | None = None,
    event_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> MatchFilters:
    return MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        venue=venue,
        city=city,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@chase_tools.tool()
def get_chase_analysis(
    team: Annotated[str | None, "Chasing team (omit for leaderboard of all teams)"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    venue: Annotated[str | None, "Filter: venue (partial)"] = None,
    city: Annotated[str | None, "Filter: city (partial)"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    target_min: Annotated[int | None, "Minimum target runs (e.g. 300)"] = None,
    target_max: Annotated[int | None, "Maximum target runs"] = None,
    limit: Annotated[int, "Number of results to return"] = 20,
) -> dict[str, Any]:
    """How good are teams at chasing? Win rates segmented by target-run buckets.

    Shows chases attempted, successful, win %, average overs used, and average
    wickets lost. When a team is specified, returns that team's record broken
    down by target range. When omitted, returns a leaderboard of the best
    chasing teams.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            venue=venue,
            city=city,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    # Extra clauses for target range and team
    extra_clauses: list[str] = []
    extra_params: list[Any] = []

    if team:
        extra_clauses.append("AND i.batting_team = ?")
        extra_params.append(team)
    if target_min is not None:
        extra_clauses.append("AND i.target_runs >= ?")
        extra_params.append(target_min)
    if target_max is not None:
        extra_clauses.append("AND i.target_runs <= ?")
        extra_params.append(target_max)

    extra_sql = " ".join(extra_clauses)

    if team:
        # Per-team breakdown by target bucket
        sql = f"""
        WITH chases AS (
            SELECT
                i.batting_team,
                i.target_runs,
                i.total_overs,
                i.total_wickets,
                CASE WHEN m.outcome_winner = i.batting_team THEN 1 ELSE 0 END AS won,
                CASE
                    WHEN i.target_runs < 150 THEN '<150'
                    WHEN i.target_runs < 200 THEN '150-199'
                    WHEN i.target_runs < 250 THEN '200-249'
                    WHEN i.target_runs < 300 THEN '250-299'
                    WHEN i.target_runs < 350 THEN '300-349'
                    ELSE '350+'
                END AS target_bucket,
                CASE
                    WHEN i.target_runs < 150 THEN 1
                    WHEN i.target_runs < 200 THEN 2
                    WHEN i.target_runs < 250 THEN 3
                    WHEN i.target_runs < 300 THEN 4
                    WHEN i.target_runs < 350 THEN 5
                    ELSE 6
                END AS bucket_order
            FROM innings i
            JOIN matches m ON m.id = i.match_id
            WHERE i.target_runs IS NOT NULL
              AND i.super_over = false
              {f.and_clause}
              {extra_sql}
        )
        SELECT
            target_bucket,
            COUNT(*) AS chases_attempted,
            SUM(won) AS chases_won,
            ROUND(100.0 * SUM(won) / NULLIF(COUNT(*), 0), 1) AS win_pct,
            ROUND(AVG(total_overs), 1) AS avg_overs_used,
            ROUND(AVG(total_wickets), 1) AS avg_wickets_lost
        FROM chases
        GROUP BY target_bucket, bucket_order
        ORDER BY bucket_order
        """
        rows = query(sql, [*f.params, *extra_params])
        return {"team": team, "by_target_range": rows}
    else:
        # Leaderboard of best chasing teams
        sql = f"""
        WITH chases AS (
            SELECT
                i.batting_team,
                i.target_runs,
                i.total_overs,
                i.total_wickets,
                CASE WHEN m.outcome_winner = i.batting_team THEN 1 ELSE 0 END AS won
            FROM innings i
            JOIN matches m ON m.id = i.match_id
            WHERE i.target_runs IS NOT NULL
              AND i.super_over = false
              {f.and_clause}
              {extra_sql}
        )
        SELECT
            batting_team AS team,
            COUNT(*) AS chases_attempted,
            SUM(won) AS chases_won,
            ROUND(100.0 * SUM(won) / NULLIF(COUNT(*), 0), 1) AS win_pct,
            ROUND(AVG(total_overs), 1) AS avg_overs_used,
            ROUND(AVG(total_wickets), 1) AS avg_wickets_lost
        FROM chases
        GROUP BY batting_team
        HAVING COUNT(*) >= 5
        ORDER BY win_pct DESC
        LIMIT ?
        """
        rows = query(sql, [*f.params, *extra_params, limit])
        return {"leaderboard": rows}


@chase_tools.tool()
def get_chase_heroes(
    player_id: Annotated[str | None, "Filter: specific player ID"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    target_min: Annotated[int | None, "Minimum target runs"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    min_innings: Annotated[int, "Minimum innings qualification"] = 5,
    limit: Annotated[int, "Number of results to return"] = 20,
) -> dict[str, Any]:
    """Who thrives under pressure? Top individual batting performers in successful chases.

    Aggregates batting stats only in innings where the chasing team won.
    Shows innings, runs, average, strike rate, not-outs, fifties, and centuries
    in successful run chases.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            team=team,
            date_from=date_from,
            date_to=date_to,
        )
    )

    extra_clauses: list[str] = []
    extra_params: list[Any] = []

    if player_id:
        extra_clauses.append("AND bs.player_id = ?")
        extra_params.append(player_id)
    if target_min is not None:
        extra_clauses.append("AND i.target_runs >= ?")
        extra_params.append(target_min)

    extra_sql = " ".join(extra_clauses)

    sql = f"""
    WITH chase_batting AS (
        SELECT
            bs.player_id,
            p.name,
            p.country,
            COUNT(*) AS innings,
            SUM(bs.runs) AS runs,
            SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END) AS not_outs,
            SUM(bs.balls_faced) AS balls_faced,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(SUM(bs.balls_faced), 0) * 100, 2) AS strike_rate,
            SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties,
            SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS centuries
        FROM batting_scorecard bs
        JOIN innings i ON i.id = bs.innings_id
        JOIN matches m ON m.id = bs.match_id
        JOIN players p ON p.id = bs.player_id
        WHERE i.target_runs IS NOT NULL
          AND i.super_over = false
          AND m.outcome_winner = i.batting_team
          {f.and_clause}
          {extra_sql}
        GROUP BY bs.player_id, p.name, p.country
        HAVING COUNT(*) >= ?
    )
    SELECT
        name,
        country,
        innings,
        runs,
        not_outs,
        average,
        strike_rate,
        fifties,
        centuries
    FROM chase_batting
    ORDER BY runs DESC
    LIMIT ?
    """
    rows = query(sql, [*f.params, *extra_params, min_innings, limit])
    return {"min_innings": min_innings, "heroes": rows}
