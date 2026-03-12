"""Match search and full scorecard retrieval."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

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
            m.player_of_match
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
