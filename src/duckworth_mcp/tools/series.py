"""Series & tour analysis: search, detail, comparison, and records."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one

series_tools = FastMCP("series-tools")


@series_tools.tool()
def search_series(
    query_str: Annotated[str | None, "Search term for series/event name (partial)"] = None,
    team: Annotated[str | None, "Filter: team involved in the series"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict[str, Any]]:
    """Which series or tours have been played? Search for series by name, team, format, or date range.

    Returns series metadata including teams, dates, match count, winner, and
    score line. Accepts partial name matching.
    """
    clauses: list[str] = []
    params: list[Any] = []

    if query_str:
        clauses.append("s.event_name ILIKE ?")
        params.append(f"%{query_str}%")
    if team:
        # Bilateral: match team1/team2. Tournament: check matches table.
        clauses.append("""(
            (s.series_type = 'bilateral' AND (s.team1 = ? OR s.team2 = ?))
            OR (s.series_type = 'tournament' AND s.id IN (
                SELECT m.series_id FROM matches m WHERE m.team1 = ? OR m.team2 = ?
            ))
        )""")
        params.extend([team, team, team, team])
    if match_type:
        clauses.append("s.match_type = ?")
        params.append(match_type)
    if season:
        clauses.append("s.season = ?")
        params.append(season)
    if date_from:
        clauses.append("s.start_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("s.end_date <= ?")
        params.append(date_to)

    where = "WHERE " + " AND ".join(clauses) if clauses else ""

    rows = query(
        f"""
        SELECT
            s.id,
            s.event_name,
            s.season,
            s.match_type,
            s.series_type,
            s.team1,
            s.team2,
            s.start_date,
            s.end_date,
            s.num_teams,
            s.total_matches,
            s.winner,
            s.score_line,
            s.significance
        FROM series s
        {where}
        ORDER BY s.start_date DESC
        LIMIT ?
        """,
        [*params, limit],
    )
    if not rows:
        return [{"info": "No series found matching the given criteria"}]
    return rows


@series_tools.tool()
def get_series_detail(
    series_id: Annotated[str, "The series ID to retrieve details for"],
) -> dict[str, Any]:
    """What happened in a specific series? Full detail with matches, batting/bowling leaders, and milestones.

    Returns series metadata, all matches with results, top run-scorers and
    wicket-takers, and notable milestones achieved during the series.
    """
    series = query_one("SELECT * FROM series WHERE id = ?", [series_id])
    if not series:
        return {"error": f"Series '{series_id}' not found"}

    matches = query(
        """
        SELECT
            m.id,
            m.start_date,
            m.venue,
            m.city,
            m.team1,
            m.team2,
            m.outcome_winner,
            m.outcome_by_type,
            m.outcome_by_amount,
            m.outcome_result,
            m.player_of_match
        FROM matches m
        WHERE m.series_id = ?
        ORDER BY m.start_date
        """,
        [series_id],
    )

    batting_leaders = query(
        """
        SELECT
            p.name,
            COUNT(*) AS innings,
            SUM(bs.runs) AS runs,
            MAX(bs.runs) AS high_score,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
            SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
            SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties
        FROM batting_scorecard bs
        JOIN matches m ON m.id = bs.match_id
        JOIN players p ON p.id = bs.player_id
        WHERE m.series_id = ?
        GROUP BY bs.player_id, p.name
        ORDER BY runs DESC
        LIMIT 10
        """,
        [series_id],
    )

    bowling_leaders = query(
        """
        SELECT
            p.name,
            COUNT(*) AS innings,
            SUM(bw.wickets) AS wickets,
            SUM(bw.runs_conceded) AS runs_conceded,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.overs), 0), 2) AS economy,
            SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        JOIN players p ON p.id = bw.player_id
        WHERE m.series_id = ?
        GROUP BY bw.player_id, p.name
        ORDER BY wickets DESC
        LIMIT 10
        """,
        [series_id],
    )

    milestones = query(
        """
        SELECT
            p.name AS player,
            ml.milestone_type,
            ml.value,
            ml.career_count,
            m.start_date,
            m.venue
        FROM milestones ml
        JOIN matches m ON m.id = ml.match_id
        JOIN players p ON p.id = ml.player_id
        WHERE m.series_id = ?
        ORDER BY m.start_date, ml.milestone_type
        """,
        [series_id],
    )

    return {
        "series": series,
        "matches": matches,
        "batting_leaders": batting_leaders,
        "bowling_leaders": bowling_leaders,
        "milestones": milestones,
    }


@series_tools.tool()
def get_series_comparison(
    series_id_1: Annotated[str, "First series ID"],
    series_id_2: Annotated[str, "Second series ID"],
) -> dict[str, Any]:
    """How do two series compare? Side-by-side comparison of batting averages, bowling averages, run rates, and results.

    Compares aggregate stats between two series including average scores,
    run rates, wickets per match, and result breakdowns.
    """

    def _series_agg(sid: str) -> dict[str, Any] | None:
        return query_one(
            """
            SELECT
                s.event_name,
                s.season,
                s.total_matches,
                s.winner,
                s.score_line,
                ROUND(AVG(i.total_runs)::DOUBLE, 1) AS avg_innings_score,
                ROUND(AVG(i.total_runs / NULLIF(i.total_overs, 0))::DOUBLE, 2) AS avg_run_rate,
                ROUND(AVG(i.total_wickets)::DOUBLE, 1) AS avg_wickets_per_innings,
                SUM(i.total_runs) AS total_runs,
                SUM(i.total_wickets) AS total_wickets
            FROM series s
            JOIN matches m ON m.series_id = s.id
            JOIN innings i ON i.match_id = m.id
            WHERE s.id = ?
            GROUP BY s.id, s.event_name, s.season, s.total_matches, s.winner, s.score_line
            """,
            [sid],
        )

    s1 = _series_agg(series_id_1)
    s2 = _series_agg(series_id_2)

    if not s1:
        return {"error": f"Series '{series_id_1}' not found or has no match data"}
    if not s2:
        return {"error": f"Series '{series_id_2}' not found or has no match data"}

    return {
        "series_1": s1,
        "series_2": s2,
    }


@series_tools.tool()
def get_series_records(
    record_type: Annotated[
        Literal[
            "highest_team_total",
            "lowest_team_total",
            "highest_individual_score",
            "best_bowling",
            "biggest_win",
            "closest_win",
        ],
        "Type of series record to look up",
    ],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    limit: Annotated[int, "Number of records to return"] = 10,
) -> list[dict[str, Any]]:
    """What are the all-time series records? Highest totals, best individual performances, biggest wins.

    Returns top records across all series for the selected record type,
    with match and series context.
    """
    mt_clause = "AND m.match_type = ?" if match_type else ""
    mt_params: list[Any] = [match_type] if match_type else []

    if record_type == "highest_team_total":
        sql = f"""
        SELECT
            i.batting_team AS team,
            i.total_runs AS score,
            i.total_wickets AS wickets,
            i.total_overs AS overs,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        LEFT JOIN series s ON s.id = m.series_id
        WHERE 1=1 {mt_clause}
        ORDER BY i.total_runs DESC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])

    elif record_type == "lowest_team_total":
        sql = f"""
        SELECT
            i.batting_team AS team,
            i.total_runs AS score,
            i.total_wickets AS wickets,
            i.total_overs AS overs,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        LEFT JOIN series s ON s.id = m.series_id
        WHERE i.total_wickets = 10 {mt_clause}
        ORDER BY i.total_runs ASC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])

    elif record_type == "highest_individual_score":
        sql = f"""
        SELECT
            p.name,
            bs.runs,
            bs.balls_faced,
            bs.not_out,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM batting_scorecard bs
        JOIN matches m ON m.id = bs.match_id
        JOIN players p ON p.id = bs.player_id
        LEFT JOIN series s ON s.id = m.series_id
        WHERE 1=1 {mt_clause}
        ORDER BY bs.runs DESC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])

    elif record_type == "best_bowling":
        sql = f"""
        SELECT
            p.name,
            bw.wickets,
            bw.runs_conceded,
            bw.overs,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        JOIN players p ON p.id = bw.player_id
        LEFT JOIN series s ON s.id = m.series_id
        WHERE 1=1 {mt_clause}
        ORDER BY bw.wickets DESC, bw.runs_conceded ASC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])

    elif record_type == "biggest_win":
        sql = f"""
        SELECT
            m.outcome_winner AS winner,
            m.team1,
            m.team2,
            m.outcome_by_type,
            m.outcome_by_amount,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM matches m
        LEFT JOIN series s ON s.id = m.series_id
        WHERE m.outcome_by_amount IS NOT NULL {mt_clause}
        ORDER BY
            CASE WHEN m.outcome_by_type = 'runs' THEN m.outcome_by_amount ELSE 0 END DESC,
            CASE WHEN m.outcome_by_type = 'wickets' THEN m.outcome_by_amount ELSE 0 END DESC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])

    else:  # closest_win — sort runs and wickets separately, interleave by margin
        # Wins by 1 wicket or 1-10 runs are "closest"; use fractional ranking
        # to make wicket margins comparable: 1 wkt ~ 5 runs, 2 wkt ~ 20 runs, etc.
        sql = f"""
        SELECT
            m.outcome_winner AS winner,
            m.team1,
            m.team2,
            m.outcome_by_type,
            m.outcome_by_amount,
            m.start_date,
            m.venue,
            s.event_name AS series
        FROM matches m
        LEFT JOIN series s ON s.id = m.series_id
        WHERE m.outcome_by_amount IS NOT NULL
          AND m.outcome_by_amount > 0
          {mt_clause}
        ORDER BY
            CASE
                WHEN m.outcome_by_type = 'runs' THEN m.outcome_by_amount
                WHEN m.outcome_by_type = 'wickets' THEN m.outcome_by_amount * 15
                WHEN m.outcome_by_type = 'innings' THEN 500
                ELSE m.outcome_by_amount * 50
            END ASC
        LIMIT ?
        """
        return query(sql, [*mt_params, limit])
