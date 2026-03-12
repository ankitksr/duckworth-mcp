"""Era analysis: captaincy and coaching eras, win records, and comparisons."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP

from duckworth_mcp.db import query, query_one

era_tools = FastMCP("era-tools")


@era_tools.tool()
def get_eras(
    team: Annotated[str, "Team name"],
    era_type: Annotated[Literal["captaincy", "coaching"] | None, "Filter by era type"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
) -> list[dict[str, Any]]:
    """Who has led or coached a team and when? List all eras for a team.

    Returns each era's person, type, match format, start/end dates, and duration.
    """
    clauses = ["e.team = ?"]
    params: list[Any] = [team]

    if era_type:
        clauses.append("e.era_type = ?")
        params.append(era_type)
    if match_type:
        clauses.append("e.match_type = ?")
        params.append(match_type)

    where = "WHERE " + " AND ".join(clauses)

    rows = query(
        f"""
        SELECT
            e.id,
            e.person_name,
            e.era_type,
            e.match_type,
            e.start_date,
            e.end_date,
            e.start_series_id,
            e.end_series_id,
            CASE
                WHEN e.end_date IS NOT NULL
                THEN DATEDIFF('day', e.start_date::DATE, e.end_date::DATE)
                ELSE DATEDIFF('day', e.start_date::DATE, CURRENT_DATE)
            END AS duration_days
        FROM eras e
        {where}
        ORDER BY e.start_date DESC
        """,
        params,
    )
    if not rows:
        return [{"info": f"No eras found for {team}"}]
    return rows


@era_tools.tool()
def get_era_stats(
    team: Annotated[str, "Team name"],
    person_name: Annotated[str, "Captain or coach name"],
    era_type: Annotated[Literal["captaincy", "coaching"], "Type of era"] = "captaincy",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
) -> dict[str, Any]:
    """What was a captain's or coach's record? Win/loss/draw stats, average scores, top performers during an era.

    Cross-references the eras table with matches by date range to compute
    results, average innings scores, and leading run-scorers and wicket-takers.
    """
    # Find the era
    era_clauses = ["e.team = ?", "e.person_name ILIKE ?", "e.era_type = ?"]
    era_params: list[Any] = [team, f"%{person_name}%", era_type]
    if match_type:
        era_clauses.append("e.match_type = ?")
        era_params.append(match_type)

    era = query_one(
        f"""
        SELECT * FROM eras e
        WHERE {" AND ".join(era_clauses)}
        ORDER BY e.start_date DESC
        LIMIT 1
        """,
        era_params,
    )
    if not era:
        return {"error": f"No {era_type} era found for {person_name} with {team}"}

    # Match date range filter
    date_clauses = ["(m.team1 = ? OR m.team2 = ?)", "m.start_date >= ?"]
    date_params: list[Any] = [team, team, era["start_date"]]

    if era["end_date"]:
        date_clauses.append("m.start_date <= ?")
        date_params.append(era["end_date"])
    if match_type:
        date_clauses.append("m.match_type = ?")
        date_params.append(match_type)

    date_where = "WHERE " + " AND ".join(date_clauses)

    # Win/loss/draw record
    record = query_one(
        f"""
        SELECT
            COUNT(*) AS matches,
            COUNT(*) FILTER (WHERE m.outcome_winner = ?) AS wins,
            COUNT(*) FILTER (WHERE m.outcome_winner IS NOT NULL AND m.outcome_winner != ?) AS losses,
            COUNT(*) FILTER (WHERE m.outcome_result = 'draw') AS draws,
            COUNT(*) FILTER (WHERE m.outcome_result = 'tie') AS ties,
            COUNT(*) FILTER (WHERE m.outcome_result = 'no result') AS no_results,
            ROUND(100.0 * COUNT(*) FILTER (WHERE m.outcome_winner = ?) / NULLIF(COUNT(*), 0), 1) AS win_pct
        FROM matches m
        {date_where}
        """,
        [team, team, team, *date_params],
    )

    # Average scores
    avg_scores = query_one(
        f"""
        SELECT
            ROUND(AVG(i.total_runs)::DOUBLE, 1) AS avg_score,
            ROUND(AVG(i.total_runs / NULLIF(i.total_overs, 0))::DOUBLE, 2) AS avg_run_rate
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        WHERE i.batting_team = ?
        AND {" AND ".join(date_clauses)}
        """,
        [team, *date_params],
    )

    # Top performers
    top_batters = query(
        f"""
        SELECT
            p.name,
            SUM(bs.runs) AS runs,
            COUNT(*) AS innings,
            ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average
        FROM batting_scorecard bs
        JOIN matches m ON m.id = bs.match_id
        JOIN players p ON p.id = bs.player_id
        {date_where}
        GROUP BY bs.player_id, p.name
        ORDER BY runs DESC
        LIMIT 5
        """,
        date_params,
    )

    top_bowlers = query(
        f"""
        SELECT
            p.name,
            SUM(bw.wickets) AS wickets,
            COUNT(*) AS innings,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        JOIN players p ON p.id = bw.player_id
        {date_where}
        GROUP BY bw.player_id, p.name
        HAVING SUM(bw.wickets) > 0
        ORDER BY wickets DESC
        LIMIT 5
        """,
        date_params,
    )

    return {
        "era": {
            "person": era["person_name"],
            "era_type": era["era_type"],
            "team": team,
            "match_type": era["match_type"],
            "start_date": era["start_date"],
            "end_date": era["end_date"],
        },
        "record": record,
        "avg_scores": avg_scores,
        "top_batters": top_batters,
        "top_bowlers": top_bowlers,
    }


@era_tools.tool()
def get_era_comparison(
    team: Annotated[str, "Team name"],
    person1: Annotated[str, "First captain/coach name"],
    person2: Annotated[str, "Second captain/coach name"],
    era_type: Annotated[Literal["captaincy", "coaching"], "Type of era to compare"] = "captaincy",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
) -> dict[str, Any]:
    """How do two captains or coaches compare? Side-by-side era comparison with W/L/D, win%, and top performers.

    Retrieves full era stats for both individuals and returns them together
    for easy comparison.
    """
    kwargs: dict[str, Any] = dict(team=team, era_type=era_type, match_type=match_type)
    stats1 = get_era_stats(person_name=person1, **kwargs)
    stats2 = get_era_stats(person_name=person2, **kwargs)

    return {
        "team": team,
        "era_type": era_type,
        "person1": stats1,
        "person2": stats2,
    }
