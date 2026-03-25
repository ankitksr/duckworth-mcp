"""Match search and full scorecard retrieval."""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

match_tools = FastMCP("match-tools")


@match_tools.tool()
def search_matches(
    team: Annotated[str | None, "Filter: team involved in the match"] = None,
    opposition: Annotated[str | None, "Filter: other team in the match"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    venue: Annotated[str | None, "Filter: venue name (partial match)"] = None,
    city: Annotated[str | None, "Filter: city name (partial match)"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
    offset: Annotated[int, "Number of results to skip (for pagination)"] = 0,
) -> dict[str, Any]:
    """Which matches were played? Search for matches by team, venue, date, format.

    Returns a paginated list of matches with key details: teams, result, date,
    venue, and event. Use offset/limit for pagination through large result sets.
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

    count_row = query_one(
        f"SELECT COUNT(*) AS total FROM matches m {f.where}",
        f.params,
    )
    total = count_row["total"] if count_row else 0

    rows = query(
        f"""
        SELECT
            m.id,
            m.match_type,
            m.gender,
            m.team1,
            m.team2,
            m.start_date,
            m.venue,
            m.city,
            m.event_name,
            m.season,
            m.outcome_winner,
            m.outcome_by_type,
            m.outcome_by_amount,
            m.outcome_result,
            m.player_of_match,
            m.event_stage
        FROM matches m
        {f.where}
        ORDER BY m.start_date DESC
        LIMIT ? OFFSET ?
        """,
        [*f.params, limit, offset],
    )

    return {"total": total, "limit": limit, "offset": offset, "matches": rows}


@match_tools.tool()
def get_match_scorecard(
    match_id: Annotated[str, "The match ID to retrieve the scorecard for"],
) -> dict[str, Any]:
    """What happened in a specific match? Full scorecard with batting, bowling, and fall of wickets.

    Returns the complete match info along with every innings' batting scorecard,
    bowling figures, and fall-of-wickets progression.
    """
    match = query_one("SELECT * FROM matches WHERE id = ?", [match_id])
    if not match:
        return {"error": f"Match '{match_id}' not found"}

    innings_rows = query(
        """
        SELECT *
        FROM innings
        WHERE match_id = ?
        ORDER BY innings_number
        """,
        [match_id],
    )

    innings_data: list[dict[str, Any]] = []
    for inn in innings_rows:
        inn_id = inn["id"]

        batting = query(
            """
            SELECT
                bs.batting_position,
                p.name AS batter,
                bs.runs,
                bs.balls_faced,
                bs.fours,
                bs.sixes,
                bs.strike_rate,
                bs.not_out,
                bs.dismissal_kind,
                bs.dismissal_text
            FROM batting_scorecard bs
            JOIN players p ON p.id = bs.player_id
            WHERE bs.innings_id = ?
            ORDER BY bs.batting_position
            """,
            [inn_id],
        )

        bowling = query(
            """
            SELECT
                p.name AS bowler,
                bw.overs,
                bw.maidens,
                bw.runs_conceded,
                bw.wickets,
                bw.economy,
                bw.wides,
                bw.noballs,
                bw.dot_balls
            FROM bowling_scorecard bw
            JOIN players p ON p.id = bw.player_id
            WHERE bw.innings_id = ?
            ORDER BY bw.id
            """,
            [inn_id],
        )

        fow = query(
            """
            SELECT
                fw.wicket_number,
                p.name AS player_out,
                fw.runs_at_fall,
                fw.overs_at_fall,
                fw.partnership_runs
            FROM fall_of_wickets fw
            JOIN players p ON p.id = fw.player_out_id
            WHERE fw.innings_id = ?
            ORDER BY fw.wicket_number
            """,
            [inn_id],
        )

        innings_data.append(
            {
                "innings_number": inn["innings_number"],
                "batting_team": inn["batting_team"],
                "bowling_team": inn["bowling_team"],
                "total_runs": inn["total_runs"],
                "total_wickets": inn["total_wickets"],
                "total_overs": inn["total_overs"],
                "declared": inn["declared"],
                "target_runs": inn["target_runs"],
                "batting": batting,
                "bowling": bowling,
                "fall_of_wickets": fow,
            }
        )

    return {"match": match, "innings": innings_data}


@match_tools.tool()
def get_super_over_results(
    team: Annotated[str | None, "Filter: team involved"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> dict[str, Any]:
    """Which matches were decided by super overs? Lists matches that went to a
    super over, showing each team's super over score and the match winner.

    Includes summary stats: total super overs in the dataset and win rate when
    batting first in the super over.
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

    # Find matches with super overs, plus each team's super over score.
    rows = query(
        f"""
        WITH super_over_matches AS (
            SELECT DISTINCT match_id
            FROM innings
            WHERE super_over = true
        ),
        super_over_scores AS (
            SELECT
                i.match_id,
                i.innings_number,
                i.batting_team,
                i.bowling_team,
                i.total_runs,
                i.total_wickets,
                i.total_overs
            FROM innings i
            JOIN super_over_matches som ON som.match_id = i.match_id
            WHERE i.super_over = true
            ORDER BY i.innings_number
        )
        SELECT
            m.id AS match_id,
            m.match_type,
            m.gender,
            m.team1,
            m.team2,
            m.start_date,
            m.venue,
            m.city,
            m.event_name,
            m.event_stage,
            m.season,
            m.outcome_winner,
            so1.batting_team AS so_batting_first_team,
            so1.total_runs AS so_batting_first_runs,
            so1.total_wickets AS so_batting_first_wickets,
            so2.batting_team AS so_batting_second_team,
            so2.total_runs AS so_batting_second_runs,
            so2.total_wickets AS so_batting_second_wickets
        FROM matches m
        JOIN super_over_matches som ON som.match_id = m.id
        LEFT JOIN super_over_scores so1
            ON so1.match_id = m.id AND so1.innings_number = (
                SELECT MIN(s.innings_number) FROM super_over_scores s WHERE s.match_id = m.id
            )
        LEFT JOIN super_over_scores so2
            ON so2.match_id = m.id AND so2.innings_number = (
                SELECT MAX(s.innings_number) FROM super_over_scores s
                WHERE s.match_id = m.id AND s.innings_number > so1.innings_number
            )
        {f.where}
        ORDER BY m.start_date DESC
        LIMIT ?
        """,
        [*f.params, limit],
    )

    # Summary stats.
    total_super_overs = (
        len(rows)
        if len(rows) < limit
        else query_one(
            f"""
        SELECT COUNT(DISTINCT i.match_id) AS total
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        WHERE i.super_over = true
        {f.and_clause}
        """,
            f.params,
        )
    )

    if isinstance(total_super_overs, dict):
        total_super_overs = total_super_overs["total"]

    # Win rate when batting first in the super over.
    bat_first_wins = 0
    bat_first_total = 0
    for row in rows:
        if row.get("so_batting_first_team") and row.get("outcome_winner"):
            bat_first_total += 1
            if row["so_batting_first_team"] == row["outcome_winner"]:
                bat_first_wins += 1

    bat_first_win_pct = round(bat_first_wins / bat_first_total * 100, 1) if bat_first_total else None

    return {
        "total_super_overs": total_super_overs,
        "bat_first_in_super_over_wins": bat_first_wins,
        "bat_first_in_super_over_total": bat_first_total,
        "bat_first_in_super_over_win_pct": bat_first_win_pct,
        "limit": limit,
        "matches": rows,
    }
