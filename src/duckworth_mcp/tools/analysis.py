"""Advanced analytical tools: what-if scenarios, emerging players, discipline stats, milestone tracking."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

analysis_tools = FastMCP("analysis-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None = None,
    gender: str | None = None,
    team: str | None = None,
    opposition: str | None = None,
    venue: str | None = None,
    city: str | None = None,
    season: str | None = None,
    event_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> MatchFilters:
    return MatchFilters(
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


def _resolve_player_id(player_name: str) -> dict[str, Any] | None:
    row = query_one("SELECT * FROM players WHERE name ILIKE ?", [player_name])
    if row:
        return row
    rows = query(
        "SELECT * FROM players WHERE name ILIKE ? ORDER BY name LIMIT 1",
        [f"%{player_name}%"],
    )
    return rows[0] if rows else None


# Phase boundaries: (start_inclusive, end_exclusive) on 0-indexed over_number.
# Must stay in sync with PHASE_RANGES in phases.py (which uses BETWEEN, so inclusive).
# T20-only defaults here; phases.py handles per-format ranges.
_PHASE_OVERS: dict[str, tuple[int, int]] = {
    "powerplay": (0, 6),
    "middle": (6, 15),
    "death": (15, 20),
}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@analysis_tools.tool()
def get_what_if(
    player_name: Annotated[str, "Player name (or partial match)"],
    perspective: Annotated[
        Literal["batting", "bowling"], "Batting or bowling counterfactual"
    ] = "batting",
    exclude_opposition: Annotated[str | None, "Opposition team to exclude"] = None,
    exclude_venue: Annotated[str | None, "Venue to exclude (partial match)"] = None,
    exclude_event: Annotated[str | None, "Event/series to exclude (partial match)"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
) -> dict[str, Any]:
    """What would a player's stats look like without certain matches? Counterfactual career stats.

    Recalculates career batting or bowling stats after excluding matches against
    a specific opposition, at a specific venue, or in a specific event. Shows
    original stats, modified stats, and the delta.
    """
    player = _resolve_player_id(player_name)
    if not player:
        return {"error": f"Player '{player_name}' not found"}

    pid = player["id"]
    f = build_match_filters(_build_filters(match_type=match_type, gender=gender))

    # Build exclusion clauses
    excl_clauses: list[str] = []
    excl_params: list[Any] = []
    if exclude_opposition:
        excl_clauses.append("AND NOT (m.team1 = ? OR m.team2 = ?)")
        excl_params.extend([exclude_opposition, exclude_opposition])
    if exclude_venue:
        excl_clauses.append("AND m.venue NOT ILIKE ?")
        excl_params.append(f"%{exclude_venue}%")
    if exclude_event:
        excl_clauses.append("AND (m.event_name IS NULL OR m.event_name NOT ILIKE ?)")
        excl_params.append(f"%{exclude_event}%")

    excl_sql = " ".join(excl_clauses)

    if perspective == "batting":

        def _bat_agg(extra_where: str, extra_params: list[Any]) -> dict[str, Any] | None:
            return query_one(
                f"""
                SELECT
                    COUNT(*) AS innings,
                    SUM(bs.runs) AS runs,
                    SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END) AS not_outs,
                    ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
                    ROUND(SUM(bs.runs)::DOUBLE / NULLIF(SUM(bs.balls_faced), 0) * 100, 2) AS strike_rate,
                    SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                    SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties
                FROM batting_scorecard bs
                JOIN matches m ON m.id = bs.match_id
                WHERE bs.player_id = ? {f.and_clause} {extra_where}
                """,
                [pid, *f.params, *extra_params],
            )

        original = _bat_agg("", [])
        modified = _bat_agg(excl_sql, excl_params)
    else:

        def _bowl_agg(extra_where: str, extra_params: list[Any]) -> dict[str, Any] | None:
            return query_one(
                f"""
                SELECT
                    COUNT(*) AS innings,
                    SUM(bw.wickets) AS wickets,
                    SUM(bw.runs_conceded) AS runs_conceded,
                    ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average,
                    ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.overs), 0), 2) AS economy,
                    SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls
                FROM bowling_scorecard bw
                JOIN matches m ON m.id = bw.match_id
                WHERE bw.player_id = ? {f.and_clause} {extra_where}
                """,
                [pid, *f.params, *extra_params],
            )

        original = _bowl_agg("", [])
        modified = _bowl_agg(excl_sql, excl_params)

    if not original or original.get("innings", 0) == 0:
        return {"player": player["name"], "error": f"No {perspective} data found"}

    # Compute deltas
    deltas: dict[str, Any] = {}
    if original and modified:
        for key in original:
            if (
                isinstance(original[key], (int, float))
                and original[key] is not None
                and modified.get(key) is not None
            ):
                deltas[key] = round(modified[key] - original[key], 2)

    return {
        "player": player["name"],
        "perspective": perspective,
        "exclusions": {
            "opposition": exclude_opposition,
            "venue": exclude_venue,
            "event": exclude_event,
        },
        "original": original,
        "modified": modified,
        "deltas": deltas,
    }


@analysis_tools.tool()
def get_emerging_players(
    perspective: Annotated[
        Literal["batting", "bowling"], "Batting or bowling improvement"
    ] = "batting",
    recent_months: Annotated[int, "Recent window size in months (e.g. 24 for 2 years)"] = 24,
    improvement_threshold: Annotated[float, "Minimum % improvement to qualify"] = 20.0,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict[str, Any]]:
    """Which players are improving the most? Find players whose recent stats significantly outperform their career baseline.

    Compares career average vs recent-period average. For batting, higher recent
    average = improvement. For bowling, lower recent average = improvement.
    """
    from datetime import date, timedelta

    f = build_match_filters(_build_filters(match_type=match_type, gender=gender))
    cutoff_date = (date.today() - timedelta(days=recent_months * 30)).isoformat()

    if perspective == "batting":
        order = "improvement_pct DESC"
        sql = f"""
        WITH career AS (
            SELECT
                bs.player_id,
                p.name,
                p.country,
                COUNT(*) AS career_innings,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS career_avg
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            JOIN players p ON p.id = bs.player_id
            WHERE 1=1 {f.and_clause}
            GROUP BY bs.player_id, p.name, p.country
            HAVING COUNT(*) >= 20
        ),
        recent AS (
            SELECT
                bs.player_id,
                COUNT(*) AS recent_innings,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS recent_avg
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            WHERE m.start_date >= ?
            {f.and_clause}
            GROUP BY bs.player_id
            HAVING COUNT(*) >= 5
        )
        SELECT
            c.name,
            c.country,
            c.career_innings,
            c.career_avg,
            r.recent_innings,
            r.recent_avg,
            ROUND((r.recent_avg - c.career_avg) / NULLIF(c.career_avg, 0) * 100, 1) AS improvement_pct
        FROM career c
        JOIN recent r ON r.player_id = c.player_id
        WHERE c.career_avg > 0 AND r.recent_avg > 0
          AND ROUND((r.recent_avg - c.career_avg) / NULLIF(c.career_avg, 0) * 100, 1) >= ?
        ORDER BY {order}
        LIMIT ?
        """
        # f.params used twice (career + recent CTEs); recent_months goes before 2nd f.params
        rows = query(sql, [*f.params, cutoff_date, *f.params, improvement_threshold, limit])
    else:
        # For bowling, lower average = better, so improvement = career_avg - recent_avg
        sql = f"""
        WITH career AS (
            SELECT
                bw.player_id,
                p.name,
                p.country,
                COUNT(*) AS career_innings,
                ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS career_avg
            FROM bowling_scorecard bw
            JOIN matches m ON m.id = bw.match_id
            JOIN players p ON p.id = bw.player_id
            WHERE 1=1 {f.and_clause}
            GROUP BY bw.player_id, p.name, p.country
            HAVING SUM(bw.wickets) >= 20
        ),
        recent AS (
            SELECT
                bw.player_id,
                COUNT(*) AS recent_innings,
                ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS recent_avg
            FROM bowling_scorecard bw
            JOIN matches m ON m.id = bw.match_id
            WHERE m.start_date >= ?
            {f.and_clause}
            GROUP BY bw.player_id
            HAVING SUM(bw.wickets) >= 5
        )
        SELECT
            c.name,
            c.country,
            c.career_innings,
            c.career_avg,
            r.recent_innings,
            r.recent_avg,
            ROUND((c.career_avg - r.recent_avg) / NULLIF(c.career_avg, 0) * 100, 1) AS improvement_pct
        FROM career c
        JOIN recent r ON r.player_id = c.player_id
        WHERE c.career_avg > 0 AND r.recent_avg > 0
          AND ROUND((c.career_avg - r.recent_avg) / NULLIF(c.career_avg, 0) * 100, 1) >= ?
        ORDER BY improvement_pct DESC
        LIMIT ?
        """
        rows = query(sql, [*f.params, cutoff_date, *f.params, improvement_threshold, limit])

    if not rows:
        return [{"info": "No players found meeting the improvement threshold"}]
    return rows


@analysis_tools.tool()
def get_discipline_stats(
    perspective: Annotated[
        Literal["batting", "bowling"], "Batting or bowling discipline"
    ] = "batting",
    phase: Annotated[
        Literal["powerplay", "middle", "death"] | None, "Match phase to analyse"
    ] = None,
    player_name: Annotated[str | None, "Filter to a specific player"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict[str, Any]]:
    """How disciplined are batters/bowlers? Dot ball %, boundary %, wide rate, extras rate from ball-by-ball data.

    Analyses deliveries-level data for discipline metrics. Optionally filter by
    match phase (powerplay 0-6, middle 6-16, death 16-50).
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            team=team,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    phase_clause = ""
    phase_params: list[Any] = []
    if phase and phase in _PHASE_OVERS:
        lo, hi = _PHASE_OVERS[phase]
        phase_clause = "AND d.over_number >= ? AND d.over_number < ?"
        phase_params = [lo, hi]

    player_clause = ""
    player_params: list[Any] = []
    if player_name:
        player = _resolve_player_id(player_name)
        if not player:
            return [{"error": f"Player '{player_name}' not found"}]
        col = "d.batter" if perspective == "batting" else "d.bowler"
        player_clause = f"AND {col} = ?"
        player_params = [player["name"]]

    group_col = "d.batter" if perspective == "batting" else "d.bowler"
    label = "batter" if perspective == "batting" else "bowler"

    sql = f"""
    SELECT
        p.name AS {label},
        COUNT(*) AS balls,
        ROUND(100.0 * COUNT(*) FILTER (WHERE d.runs_batter = 0 AND d.runs_extras = 0) / NULLIF(COUNT(*), 0), 1) AS dot_ball_pct,
        ROUND(100.0 * COUNT(*) FILTER (WHERE d.runs_batter IN (4, 6)) / NULLIF(COUNT(*), 0), 1) AS boundary_pct,
        ROUND(100.0 * COUNT(*) FILTER (WHERE d.extras_type = 'wides') / NULLIF(COUNT(*), 0), 1) AS wide_rate,
        ROUND(100.0 * COUNT(*) FILTER (WHERE d.extras_type IS NOT NULL) / NULLIF(COUNT(*), 0), 1) AS extras_rate,
        ROUND(SUM(d.runs_batter)::DOUBLE / NULLIF(COUNT(*), 0) * 100, 1) AS strike_rate
    FROM deliveries d
    JOIN matches m ON m.id = d.match_id
    JOIN players p ON p.name = {group_col}
    WHERE 1=1 {f.and_clause} {phase_clause} {player_clause}
    GROUP BY {group_col}, p.name
    HAVING COUNT(*) >= 60
    ORDER BY dot_ball_pct {"DESC" if perspective == "bowling" else "ASC"}
    LIMIT ?
    """
    rows = query(sql, [*f.params, *phase_params, *player_params, limit])
    if not rows:
        return [{"info": "No discipline data found for the given filters"}]
    return rows


@analysis_tools.tool()
def get_milestone_tracker(
    milestone_type: Annotated[
        Literal["runs", "wickets", "centuries", "fifty_plus", "five_wicket_hauls"],
        "Type of career milestone to track",
    ],
    threshold: Annotated[int | None, "Target milestone value (default: auto)"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    limit: Annotated[int, "Number of players to show"] = 10,
) -> list[dict[str, Any]]:
    """Who is closest to a major career milestone? Track players approaching landmark totals.

    Default thresholds: runs=10000, wickets=500, centuries=50, fifty_plus=100,
    five_wicket_hauls=30. Shows current count, remaining, and recent trajectory.
    """
    defaults = {
        "runs": 10000,
        "wickets": 500,
        "centuries": 50,
        "fifty_plus": 100,
        "five_wicket_hauls": 30,
    }
    target = threshold or defaults[milestone_type]
    f = build_match_filters(_build_filters(match_type=match_type, gender=gender))

    if milestone_type == "runs":
        agg_expr = "SUM(bs.runs)"
        table = "batting_scorecard bs"
    elif milestone_type == "centuries":
        agg_expr = "SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END)"
        table = "batting_scorecard bs"
    elif milestone_type == "fifty_plus":
        agg_expr = "SUM(CASE WHEN bs.runs >= 50 THEN 1 ELSE 0 END)"
        table = "batting_scorecard bs"
    elif milestone_type == "wickets":
        agg_expr = "SUM(bw.wickets)"
        table = "bowling_scorecard bw"
    else:  # five_wicket_hauls
        agg_expr = "SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END)"
        table = "bowling_scorecard bw"

    player_col = "bs.player_id" if "batting" in table else "bw.player_id"
    match_col = "bs.match_id" if "batting" in table else "bw.match_id"

    sql = f"""
    WITH totals AS (
        SELECT
            {player_col} AS player_id,
            p.name,
            p.country,
            {agg_expr} AS current_count,
            COUNT(DISTINCT {match_col}) AS matches
        FROM {table}
        JOIN matches m ON m.id = {match_col}
        JOIN players p ON p.id = {player_col}
        WHERE 1=1 {f.and_clause}
        GROUP BY {player_col}, p.name, p.country
        HAVING {agg_expr} > 0
    ),
    recent AS (
        SELECT
            {player_col} AS player_id,
            {agg_expr} AS recent_count,
            COUNT(DISTINCT {match_col}) AS recent_matches
        FROM {table}
        JOIN matches m ON m.id = {match_col}
        WHERE m.start_date >= CURRENT_DATE - INTERVAL '1 year'
        {f.and_clause}
        GROUP BY {player_col}
    )
    SELECT
        t.name,
        t.country,
        t.current_count,
        ? - t.current_count AS remaining,
        t.matches,
        COALESCE(r.recent_count, 0) AS last_year_count,
        COALESCE(r.recent_matches, 0) AS last_year_matches
    FROM totals t
    LEFT JOIN recent r ON r.player_id = t.player_id
    WHERE t.current_count < ? AND t.current_count >= ? * 0.5
    ORDER BY t.current_count DESC
    LIMIT ?
    """
    rows = query(sql, [*f.params, *f.params, target, target, target, limit])
    if not rows:
        return [{"info": f"No players found approaching {target} {milestone_type}"}]
    return rows


@analysis_tools.tool()
def get_declaration_patterns(
    team: Annotated[str | None, "Filter: declaring team"] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    innings_number: Annotated[int | None, "Filter by innings (1, 2, 3, or 4)"] = None,
    min_score: Annotated[int | None, "Minimum score at declaration"] = None,
    limit: Annotated[int, "Maximum notable declarations to return"] = 20,
) -> dict[str, Any]:
    """Analyse Test match declaration patterns: when teams declare, at what score, and the match outcome.

    Returns aggregated stats (avg declaration score by innings, win % after declaring)
    plus a list of notable individual declarations ordered by score descending.
    Declarations only occur in Test cricket.
    """
    f = build_match_filters(
        _build_filters(
            match_type="Test",
            gender=gender,
            team=team,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    # Extra filters on innings / score
    extra_clauses: list[str] = []
    extra_params: list[Any] = []
    if innings_number is not None:
        extra_clauses.append("AND i.innings_number = ?")
        extra_params.append(innings_number)
    if min_score is not None:
        extra_clauses.append("AND i.total_runs >= ?")
        extra_params.append(min_score)
    extra_sql = " ".join(extra_clauses)

    # ------------------------------------------------------------------
    # 1. Aggregated summary: avg score, count, win % by innings number
    # ------------------------------------------------------------------
    summary_sql = f"""
    SELECT
        i.innings_number,
        COUNT(*) AS declarations,
        ROUND(AVG(i.total_runs), 1) AS avg_score,
        ROUND(AVG(i.total_wickets), 1) AS avg_wickets_lost,
        ROUND(AVG(i.total_overs), 1) AS avg_overs_batted,
        MIN(i.total_runs) AS min_score,
        MAX(i.total_runs) AS max_score,
        ROUND(100.0 * COUNT(*) FILTER (WHERE m.outcome_winner = i.batting_team)
              / NULLIF(COUNT(*), 0), 1) AS win_pct_after_declaration
    FROM innings i
    JOIN matches m ON m.id = i.match_id
    WHERE i.declared = true
      AND m.match_type = 'Test'
      {f.and_clause}
      {extra_sql}
    GROUP BY i.innings_number
    ORDER BY i.innings_number
    """
    summary_rows = query(summary_sql, [*f.params, *extra_params])

    # Overall totals across all innings numbers
    overall_sql = f"""
    SELECT
        COUNT(*) AS total_declarations,
        ROUND(AVG(i.total_runs), 1) AS avg_score,
        ROUND(AVG(i.total_wickets), 1) AS avg_wickets_lost,
        ROUND(AVG(i.total_overs), 1) AS avg_overs_batted,
        ROUND(100.0 * COUNT(*) FILTER (WHERE m.outcome_winner = i.batting_team)
              / NULLIF(COUNT(*), 0), 1) AS win_pct_after_declaration
    FROM innings i
    JOIN matches m ON m.id = i.match_id
    WHERE i.declared = true
      AND m.match_type = 'Test'
      {f.and_clause}
      {extra_sql}
    """
    overall = query_one(overall_sql, [*f.params, *extra_params])

    # Score-range distribution
    ranges_sql = f"""
    SELECT
        CASE
            WHEN i.total_runs < 200 THEN 'under_200'
            WHEN i.total_runs < 300 THEN '200_299'
            WHEN i.total_runs < 400 THEN '300_399'
            WHEN i.total_runs < 500 THEN '400_499'
            WHEN i.total_runs < 600 THEN '500_599'
            ELSE '600_plus'
        END AS score_range,
        COUNT(*) AS declarations,
        ROUND(100.0 * COUNT(*) FILTER (WHERE m.outcome_winner = i.batting_team)
              / NULLIF(COUNT(*), 0), 1) AS win_pct
    FROM innings i
    JOIN matches m ON m.id = i.match_id
    WHERE i.declared = true
      AND m.match_type = 'Test'
      {f.and_clause}
      {extra_sql}
    GROUP BY score_range
    ORDER BY MIN(i.total_runs)
    """
    ranges = query(ranges_sql, [*f.params, *extra_params])

    # ------------------------------------------------------------------
    # 2. Notable individual declarations (highest scores)
    # ------------------------------------------------------------------
    notable_sql = f"""
    SELECT
        i.batting_team,
        i.bowling_team,
        i.innings_number,
        i.total_runs,
        i.total_wickets,
        i.total_overs,
        m.venue,
        m.start_date,
        m.event_name,
        m.season,
        m.outcome_winner,
        m.outcome_result,
        m.outcome_by_type,
        m.outcome_by_amount
    FROM innings i
    JOIN matches m ON m.id = i.match_id
    WHERE i.declared = true
      AND m.match_type = 'Test'
      {f.and_clause}
      {extra_sql}
    ORDER BY i.total_runs DESC
    LIMIT ?
    """
    notable = query(notable_sql, [*f.params, *extra_params, limit])

    return {
        "overall": overall,
        "by_innings_number": summary_rows,
        "by_score_range": ranges,
        "notable_declarations": notable,
    }
