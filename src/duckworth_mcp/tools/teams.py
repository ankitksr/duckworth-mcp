"""Team analytics tools.

Who has the best head-to-head record? How does the toss affect results?
What is a team's recent form and win streak?
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

team_tools = FastMCP("team-tools")


@team_tools.tool()
def get_head_to_head(
    team1: Annotated[str, "First team name"],
    team2: Annotated[str, "Second team name"],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    venue: Annotated[str | None, "Filter: venue name (partial)"] = None,
    city: Annotated[str | None, "Filter: city name (partial)"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict:
    """What is the head-to-head record between two teams? How many wins, losses, draws, and ties?"""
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
    WITH h2h AS (
        SELECT
            m.id,
            m.start_date,
            m.match_type,
            m.venue,
            m.outcome_winner,
            m.outcome_result,
            CASE
                WHEN m.outcome_winner = ? THEN 'team1_win'
                WHEN m.outcome_winner = ? THEN 'team2_win'
                WHEN m.outcome_result = 'draw' THEN 'draw'
                WHEN m.outcome_result = 'tie' THEN 'tie'
                WHEN m.outcome_result = 'no result' THEN 'no_result'
                ELSE 'no_result'
            END AS result_type
        FROM matches m
        WHERE ((m.team1 = ? AND m.team2 = ?) OR (m.team1 = ? AND m.team2 = ?))
        {filt.and_clause}
    )
    SELECT
        result_type,
        COUNT(*) AS matches
    FROM h2h
    GROUP BY result_type
    ORDER BY matches DESC
    """
    params = [team1, team2, team1, team2, team2, team1, *filt.params]
    rows = query(sql, params)

    record = {r["result_type"]: r["matches"] for r in rows}
    total = sum(r["matches"] for r in rows)

    return {
        "team1": team1,
        "team2": team2,
        "total_matches": total,
        "team1_wins": record.get("team1_win", 0),
        "team2_wins": record.get("team2_win", 0),
        "draws": record.get("draw", 0),
        "ties": record.get("tie", 0),
        "no_results": record.get("no_result", 0),
        "breakdown": rows,
    }


@team_tools.tool()
def get_toss_analysis(
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    venue: Annotated[str | None, "Filter: venue name (partial)"] = None,
    city: Annotated[str | None, "Filter: city name (partial)"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    group_by: Annotated[
        Literal["venue", "team"] | None, "Group results by 'venue', 'team', or None for overall"
    ] = None,
) -> list[dict]:
    """How does the toss affect match results? What is the bat-first vs chase win percentage?"""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        venue=venue,
        city=city,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    group_col = {
        "venue": "m.venue",
        "team": "m.toss_winner",
    }.get(group_by, "'overall'")
    group_label = group_by or "group"

    sql = f"""
    WITH toss_data AS (
        SELECT
            {group_col} AS grp,
            m.toss_decision,
            m.outcome_winner,
            m.toss_winner,
            m.outcome_result
        FROM matches m
        WHERE (m.outcome_result IS NULL OR m.outcome_result NOT IN ('no result'))
        {filt.and_clause}
    )
    SELECT
        grp AS {group_label},
        COUNT(*) AS total_matches,
        COUNT(*) FILTER (WHERE toss_decision = 'bat') AS bat_first_matches,
        COUNT(*) FILTER (WHERE toss_decision = 'field') AS field_first_matches,
        COUNT(*) FILTER (WHERE toss_decision = 'bat' AND outcome_winner = toss_winner) AS bat_first_wins,
        COUNT(*) FILTER (WHERE toss_decision = 'field' AND outcome_winner = toss_winner) AS field_first_wins,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE toss_decision = 'bat' AND outcome_winner = toss_winner)
            / NULLIF(COUNT(*) FILTER (WHERE toss_decision = 'bat'), 0), 1
        ) AS bat_first_win_pct,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE toss_decision = 'field' AND outcome_winner = toss_winner)
            / NULLIF(COUNT(*) FILTER (WHERE toss_decision = 'field'), 0), 1
        ) AS field_first_win_pct,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE outcome_winner = toss_winner)
            / NULLIF(COUNT(*), 0), 1
        ) AS toss_winner_win_pct
    FROM toss_data
    GROUP BY grp
    HAVING COUNT(*) >= 5
    ORDER BY total_matches DESC
    """
    return query(sql, filt.params)


@team_tools.tool()
def get_team_form(
    team: Annotated[str, "Team name"],
    last_n: Annotated[int, "Number of recent matches to consider"] = 10,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict:
    """What is a team's recent form? Current win/loss streak and average score over last N matches?"""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    sql = f"""
    WITH recent AS (
        SELECT
            m.id,
            m.start_date,
            m.match_type,
            m.outcome_winner,
            m.outcome_result,
            CASE
                WHEN m.outcome_winner = ? THEN 'W'
                WHEN m.outcome_result = 'draw' THEN 'D'
                WHEN m.outcome_result = 'tie' THEN 'T'
                WHEN m.outcome_result = 'no result' THEN 'NR'
                WHEN m.outcome_winner IS NOT NULL THEN 'L'
                ELSE 'NR'
            END AS result
        FROM matches m
        {filt.where}
        ORDER BY m.start_date DESC
        LIMIT ?
    ),
    team_innings AS (
        SELECT
            i.match_id,
            i.total_runs,
            i.total_overs,
            ROUND(i.total_runs / NULLIF(i.total_overs, 0), 2) AS run_rate
        FROM innings i
        JOIN recent r ON r.id = i.match_id
        WHERE i.batting_team = ?
          AND i.super_over = FALSE
    )
    SELECT
        list(r.result ORDER BY r.start_date DESC) AS results,
        COUNT(*) FILTER (WHERE r.result = 'W') AS wins,
        COUNT(*) FILTER (WHERE r.result = 'L') AS losses,
        COUNT(*) FILTER (WHERE r.result = 'D') AS draws,
        COUNT(*) FILTER (WHERE r.result = 'T') AS ties,
        COUNT(*) FILTER (WHERE r.result = 'NR') AS no_results,
        ROUND(AVG(t.total_runs), 1) AS avg_score,
        ROUND(AVG(t.run_rate), 2) AS avg_run_rate
    FROM recent r
    LEFT JOIN team_innings t ON t.match_id = r.id
    """
    params = [team, *filt.params, last_n, team]
    row = query_one(sql, params)

    if not row or not row.get("results"):
        return {"team": team, "matches": 0, "results": [], "streak": "N/A"}

    # Compute current streak
    results_list = row["results"]
    streak_char = results_list[0]
    streak_count = 0
    for r in results_list:
        if r == streak_char:
            streak_count += 1
        else:
            break
    streak = f"{streak_count}{streak_char}"

    return {
        "team": team,
        "matches": len(results_list),
        "results": results_list,
        "wins": row["wins"],
        "losses": row["losses"],
        "draws": row["draws"],
        "ties": row["ties"],
        "no_results": row["no_results"],
        "avg_score": row["avg_score"],
        "avg_run_rate": row["avg_run_rate"],
        "streak": streak,
    }
