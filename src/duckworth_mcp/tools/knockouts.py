"""Knockout / tournament stage statistics."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

knockout_tools = FastMCP("knockout-tools")

KNOCKOUT_STAGES: tuple[str, ...] = (
    "Final",
    "Semi Final",
    "Quarter Final",
    "Qualifier 1",
    "Qualifier 2",
    "Eliminator",
    "Elimination Final",
    "1st Semi Final",
    "2nd Semi Final",
    "3rd Place Play-Off",
)


def _knockout_stage_clause(
    stages: list[str] | None,
    alias: str = "m",
) -> tuple[str, list[str]]:
    """Return a SQL clause and params filtering matches to knockout stages."""
    chosen = tuple(stages) if stages else KNOCKOUT_STAGES
    placeholders = ", ".join("?" for _ in chosen)
    clause = f"{alias}.event_stage IN ({placeholders})"
    return clause, list(chosen)


@knockout_tools.tool()
def get_knockout_stats(
    stat_type: Annotated[
        Literal["batting", "bowling"], "Whether to show batting or bowling stats"
    ] = "batting",
    player_id: Annotated[str | None, "Filter: specific player ID"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    knockout_stages: Annotated[
        list[str] | None,
        "Specific knockout stages to include (default: all knockout stages)",
    ] = None,
    min_innings: Annotated[int, "Minimum innings qualification"] = 3,
    limit: Annotated[int, "Number of results to return"] = 20,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict[str, Any]:
    """Player batting or bowling stats in knockout matches (Finals, Semis, Qualifiers, etc.).

    Returns a leaderboard of player performances in tournament knockout stages.
    Use player_id for a specific player's record, or omit for a leaderboard.
    Covers Finals, Semi Finals, Quarter Finals, Qualifiers, and Eliminators.
    """
    f = build_match_filters(
        MatchFilters(
            match_type=match_type,
            gender=gender,
            team=team,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        )
    )

    stage_clause, stage_params = _knockout_stage_clause(knockout_stages)

    # Extra filter for specific player
    player_clause = ""
    player_params: list[str] = []
    if player_id:
        player_clause = "AND sc.player_id = ?"
        player_params = [player_id]

    if stat_type == "batting":
        sql = f"""
        WITH agg AS (
            SELECT
                sc.player_id,
                p.name,
                p.country,
                COUNT(*) AS innings,
                COUNT(DISTINCT sc.match_id) AS matches,
                SUM(sc.runs) AS runs,
                SUM(CASE WHEN sc.not_out THEN 1 ELSE 0 END) AS not_outs,
                MAX(sc.runs) AS high_score,
                SUM(sc.balls_faced) AS balls_faced,
                SUM(sc.fours) AS fours,
                SUM(sc.sixes) AS sixes,
                SUM(CASE WHEN sc.runs >= 100 THEN 1 ELSE 0 END) AS centuries,
                SUM(CASE WHEN sc.runs >= 50 AND sc.runs < 100 THEN 1 ELSE 0 END) AS fifties,
                ROUND(SUM(sc.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN sc.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
                ROUND(SUM(sc.runs)::DOUBLE / NULLIF(SUM(sc.balls_faced), 0) * 100, 2) AS strike_rate
            FROM batting_scorecard sc
            JOIN matches m ON m.id = sc.match_id
            JOIN players p ON p.id = sc.player_id
            WHERE {stage_clause} {f.and_clause} {player_clause}
            GROUP BY sc.player_id, p.name, p.country
            HAVING COUNT(*) >= ?
        )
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
            not_outs
        FROM agg
        ORDER BY runs DESC
        LIMIT ?
        """
        params = [*stage_params, *f.params, *player_params, min_innings, limit]

    else:
        best_stages = list(knockout_stages or KNOCKOUT_STAGES)
        best_placeholders = ", ".join("?" for _ in best_stages)
        sql = f"""
        WITH agg AS (
            SELECT
                sc.player_id,
                p.name,
                p.country,
                COUNT(*) AS innings,
                COUNT(DISTINCT sc.match_id) AS matches,
                ROUND(SUM(sc.overs)::DOUBLE, 1) AS overs,
                SUM(sc.maidens) AS maidens,
                SUM(sc.runs_conceded) AS runs_conceded,
                SUM(sc.wickets) AS wickets,
                ROUND(SUM(sc.runs_conceded)::DOUBLE / NULLIF(SUM(sc.wickets), 0), 2) AS average,
                ROUND(SUM(sc.runs_conceded)::DOUBLE / NULLIF(SUM(FLOOR(sc.overs) * 6 + ROUND((sc.overs % 1) * 10)) / 6.0, 0), 2) AS economy,
                ROUND(SUM(FLOOR(sc.overs) * 6 + ROUND((sc.overs % 1) * 10))::DOUBLE / NULLIF(SUM(sc.wickets), 0), 1) AS strike_rate,
                SUM(CASE WHEN sc.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls,
                MAX(sc.wickets) AS best_wickets,
                MIN(CASE WHEN sc.wickets = (
                    SELECT MAX(sc2.wickets)
                    FROM bowling_scorecard sc2
                    WHERE sc2.player_id = sc.player_id
                      AND sc2.match_id IN (
                          SELECT id FROM matches WHERE event_stage IN ({best_placeholders})
                      )
                ) THEN sc.runs_conceded END) AS best_runs
            FROM bowling_scorecard sc
            JOIN matches m ON m.id = sc.match_id
            JOIN players p ON p.id = sc.player_id
            WHERE {stage_clause} {f.and_clause} {player_clause}
            GROUP BY sc.player_id, p.name, p.country
            HAVING COUNT(*) >= ?
        )
        SELECT
            name,
            country,
            matches,
            innings,
            overs,
            maidens,
            runs_conceded,
            wickets,
            average,
            economy,
            strike_rate,
            five_wicket_hauls,
            CONCAT(best_wickets::VARCHAR, '/', best_runs::VARCHAR) AS best_figures
        FROM agg
        ORDER BY wickets DESC
        LIMIT ?
        """
        params = [
            *stage_params,
            *f.params,
            *player_params,
            *best_stages,
            min_innings,
            limit,
        ]

    rows = query(sql, params)
    return {
        "stat_type": stat_type,
        "knockout_stages": list(knockout_stages or KNOCKOUT_STAGES),
        "min_innings": min_innings,
        "records": rows,
    }


@knockout_tools.tool()
def get_team_knockout_record(
    team: Annotated[str, "Team name (required)"],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
) -> dict[str, Any]:
    """Team win/loss record in knockout matches across tournaments.

    Shows matches played, won, and lost at each knockout stage, an overall
    record, and a list of finals with results.
    """
    f = build_match_filters(
        MatchFilters(
            match_type=match_type,
            gender=gender,
            team=team,
            event_name=event_name,
        )
    )

    stage_clause, stage_params = _knockout_stage_clause(None)

    # Per-stage breakdown
    stage_sql = f"""
    SELECT
        m.event_stage AS stage,
        COUNT(*) AS played,
        SUM(CASE WHEN m.outcome_winner = ? THEN 1 ELSE 0 END) AS won,
        SUM(CASE WHEN m.outcome_winner IS NOT NULL AND m.outcome_winner != ? THEN 1 ELSE 0 END) AS lost,
        SUM(CASE WHEN m.outcome_winner IS NULL THEN 1 ELSE 0 END) AS no_result
    FROM matches m
    WHERE {stage_clause} {f.and_clause}
    GROUP BY m.event_stage
    ORDER BY
        CASE m.event_stage
            WHEN 'Final' THEN 1
            WHEN 'Semi Final' THEN 2
            WHEN '1st Semi Final' THEN 3
            WHEN '2nd Semi Final' THEN 4
            WHEN 'Quarter Final' THEN 5
            WHEN 'Qualifier 1' THEN 6
            WHEN 'Qualifier 2' THEN 7
            WHEN 'Eliminator' THEN 8
            WHEN 'Elimination Final' THEN 9
            WHEN '3rd Place Play-Off' THEN 10
            ELSE 11
        END
    """
    stage_rows = query(stage_sql, [team, team, *stage_params, *f.params])

    # Overall totals
    total_played = sum(r["played"] for r in stage_rows)
    total_won = sum(r["won"] for r in stage_rows)
    total_lost = sum(r["lost"] for r in stage_rows)
    total_no_result = sum(r["no_result"] for r in stage_rows)

    # Finals list
    finals_sql = f"""
    SELECT
        m.event_name,
        m.start_date,
        m.team1,
        m.team2,
        m.outcome_winner,
        m.venue,
        m.city,
        m.match_type,
        m.season
    FROM matches m
    WHERE m.event_stage = 'Final' {f.and_clause}
    ORDER BY m.start_date DESC
    """
    finals_rows = query(finals_sql, [*f.params])

    return {
        "team": team,
        "stage_breakdown": stage_rows,
        "overall": {
            "played": total_played,
            "won": total_won,
            "lost": total_lost,
            "no_result": total_no_result,
        },
        "finals": finals_rows,
    }
