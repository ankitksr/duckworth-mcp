"""Tournament summary tools.

What are the standings in a tournament? Who are the top run scorers?
Who took the most wickets in a World Cup?
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

tournament_tools = FastMCP("tournament-tools")


def _get_standings(filt_where: str, params: list) -> list[dict]:
    """Team standings: W/L/NR/Tie with points (W=2, T=1, NR=1)."""
    sql = f"""
    WITH team_results AS (
        SELECT
            m.id,
            m.outcome_winner,
            m.outcome_result,
            UNNEST([m.team1, m.team2]) AS team
        FROM matches m
        {filt_where}
    )
    SELECT
        team,
        COUNT(*) AS played,
        COUNT(*) FILTER (WHERE outcome_winner = team) AS won,
        COUNT(*) FILTER (WHERE outcome_winner IS NOT NULL AND outcome_winner != team AND outcome_result IS NULL) AS lost,
        COUNT(*) FILTER (WHERE outcome_result = 'tie') AS tied,
        COUNT(*) FILTER (WHERE outcome_result = 'draw') AS drawn,
        COUNT(*) FILTER (WHERE outcome_result = 'no result') AS no_result,
        (
            2 * COUNT(*) FILTER (WHERE outcome_winner = team)
            + COUNT(*) FILTER (WHERE outcome_result = 'tie')
            + COUNT(*) FILTER (WHERE outcome_result = 'no result')
        ) AS points,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE outcome_winner = team)
            / NULLIF(COUNT(*), 0),
            1
        ) AS win_pct
    FROM team_results
    GROUP BY team
    ORDER BY points DESC, win_pct DESC
    """
    return query(sql, params)


def _get_top_batters(filt_and: str, params: list, limit: int = 10) -> list[dict]:
    """Top batting performers in a tournament."""
    sql = f"""
    SELECT
        p.name AS player,
        i.batting_team AS team,
        COUNT(DISTINCT bs.match_id) AS matches,
        COUNT(*) AS innings,
        SUM(bs.runs) AS runs,
        MAX(bs.runs) AS highest,
        ROUND(
            SUM(bs.runs)::DOUBLE
            / NULLIF(COUNT(*) - COUNT(*) FILTER (WHERE bs.not_out), 0),
            2
        ) AS average,
        ROUND(
            100.0 * SUM(bs.runs)
            / NULLIF(SUM(bs.balls_faced), 0),
            2
        ) AS strike_rate,
        SUM(bs.fours) AS fours,
        SUM(bs.sixes) AS sixes,
        COUNT(*) FILTER (WHERE bs.runs >= 100) AS centuries,
        COUNT(*) FILTER (WHERE bs.runs >= 50 AND bs.runs < 100) AS fifties
    FROM batting_scorecard bs
    JOIN matches m ON m.id = bs.match_id
    JOIN innings i ON i.id = bs.innings_id
    JOIN players p ON p.id = bs.player_id
    WHERE 1=1
    {filt_and}
    GROUP BY p.name, i.batting_team
    HAVING SUM(bs.balls_faced) > 0
    ORDER BY runs DESC
    LIMIT ?
    """
    return query(sql, [*params, limit])


def _get_top_bowlers(filt_and: str, params: list, limit: int = 10) -> list[dict]:
    """Top bowling performers in a tournament."""
    sql = f"""
    SELECT
        p.name AS player,
        i.bowling_team AS team,
        COUNT(DISTINCT bw.match_id) AS matches,
        COUNT(*) AS innings,
        SUM(bw.wickets) AS wickets,
        ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10)) / 6.0, 0), 2) AS economy,
        ROUND(
            SUM(bw.runs_conceded)::DOUBLE
            / NULLIF(SUM(bw.wickets), 0),
            2
        ) AS average,
        ROUND(
            SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10))::DOUBLE
            / NULLIF(SUM(bw.wickets), 0),
            1
        ) AS strike_rate_bowling,
        (FIRST(bw.wickets ORDER BY bw.wickets DESC, bw.runs_conceded ASC) || '/' ||
         FIRST(bw.runs_conceded ORDER BY bw.wickets DESC, bw.runs_conceded ASC)) AS best_figures,
        COUNT(*) FILTER (WHERE bw.wickets >= 5) AS five_fers,
        COUNT(*) FILTER (WHERE bw.wickets >= 3) AS three_fers
    FROM bowling_scorecard bw
    JOIN matches m ON m.id = bw.match_id
    JOIN innings i ON i.id = bw.innings_id
    JOIN players p ON p.id = bw.player_id
    WHERE 1=1
    {filt_and}
    GROUP BY p.name, i.bowling_team
    HAVING SUM(bw.wickets) > 0
    ORDER BY wickets DESC, economy ASC
    LIMIT ?
    """
    return query(sql, [*params, limit])


@tournament_tools.tool()
def get_tournament_summary(
    event_name: Annotated[str, "Tournament / event name (partial ILIKE match)"],
    season: Annotated[str | None, "Season filter (e.g., '2023', '2023/24')"] = None,
    aspect: Annotated[
        Literal["standings", "top_batters", "top_bowlers", "summary"],
        "Which aspect to return",
    ] = "summary",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
) -> dict:
    """What are the standings in a tournament? Who are the top scorers and wicket-takers?
    Tournament overview with team standings, batting and bowling leaderboards."""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        event_name=event_name,
        season=season,
    )
    filt = build_match_filters(f)

    result: dict = {
        "event_name": event_name,
        "season": season,
    }

    if aspect in ("standings", "summary"):
        result["standings"] = _get_standings(filt.where, filt.params)

    if aspect in ("top_batters", "summary"):
        result["top_batters"] = _get_top_batters(filt.and_clause, filt.params)

    if aspect in ("top_bowlers", "summary"):
        result["top_bowlers"] = _get_top_bowlers(filt.and_clause, filt.params)

    # Add match count summary
    count_sql = f"""
    SELECT
        COUNT(*) AS total_matches,
        MIN(m.start_date) AS first_match,
        MAX(m.start_date) AS last_match
    FROM matches m
    {filt.where}
    """
    meta = query(count_sql, filt.params)
    if meta:
        result["total_matches"] = meta[0]["total_matches"]
        result["first_match"] = str(meta[0]["first_match"]) if meta[0]["first_match"] else None
        result["last_match"] = str(meta[0]["last_match"]) if meta[0]["last_match"] else None

    if result.get("total_matches", 0) == 0:
        result["info"] = (
            "No matches found for this tournament. Try a broader event_name or different season."
        )

    return result
