"""Phase and situational statistics tools.

Who is the best powerplay batter? Who excels in death overs?
How does a player perform when chasing vs setting a target?
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

phase_tools = FastMCP("phase-tools")

# Phase over ranges: (start_over_inclusive, end_over_inclusive)
# over_number is 0-indexed in Cricsheet data
PHASE_RANGES: dict[str, dict[str, tuple[int, int]]] = {
    "powerplay": {
        "T20": (0, 5),
        "IT20": (0, 5),
        "ODI": (0, 9),
        "ODM": (0, 9),
    },
    "middle": {
        "T20": (6, 14),
        "IT20": (6, 14),
        "ODI": (10, 39),
        "ODM": (10, 39),
    },
    "death": {
        "T20": (15, 19),
        "IT20": (15, 19),
        "ODI": (40, 49),
        "ODM": (40, 49),
    },
}


def _phase_clause(phase: str, match_type_alias: str = "m.match_type", over_alias: str = "d.over_number") -> str:
    """Build a CASE-based boolean clause for phase filtering across match types."""
    parts: list[str] = []
    ranges = PHASE_RANGES.get(phase, {})
    for mt, (start, end) in ranges.items():
        parts.append(f"({match_type_alias} = '{mt}' AND {over_alias} BETWEEN {start} AND {end})")
    if not parts:
        return "FALSE"
    return "(" + " OR ".join(parts) + ")"


@phase_tools.tool()
def get_phase_stats(
    phase: Annotated[Literal["powerplay", "middle", "death"], "Match phase"],
    perspective: Annotated[Literal["batting", "bowling"], "Batting or bowling stats"] = "batting",
    player_name: Annotated[str | None, "Player name (partial ILIKE match). None for leaderboard."] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict]:
    """Who are the best powerplay batters? Who bowls best in the death overs?
    Phase stats for batting or bowling in powerplay, middle, or death overs."""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        opposition=opposition,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)
    phase_filter = _phase_clause(phase)
    player_id_col = "d.batter_id" if perspective == "batting" else "d.bowler_id"

    player_clause = ""
    player_params: list[str] = []
    if player_name:
        player_clause = "AND (p.name ILIKE ? OR p.unique_name ILIKE ?)"
        player_params = [f"%{player_name}%", f"%{player_name}%"]

    if perspective == "batting":
        sql = f"""
        SELECT
            COALESCE(p.unique_name, p.name) AS player,
            p.id AS player_id,
            COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) AS balls,
            SUM(d.runs_batter) AS runs,
            COUNT(*) FILTER (
                WHERE d.wicket_player_out_id = d.batter_id
                  AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
            ) AS dismissals,
            ROUND(
                SUM(d.runs_batter)::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_player_out_id = d.batter_id
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                2
            ) AS average,
            ROUND(
                100.0 * SUM(d.runs_batter)
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                2
            ) AS strike_rate,
            ROUND(
                100.0 * COUNT(*) FILTER (WHERE d.runs_batter = 0 AND (d.extras_type IS NULL OR d.extras_type NOT IN ('wides', 'noballs')))
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                1
            ) AS dot_ball_pct,
            ROUND(
                100.0 * COUNT(*) FILTER (WHERE d.runs_batter IN (4, 6))
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                1
            ) AS boundary_pct
        FROM deliveries d
        JOIN matches m ON m.id = d.match_id
        JOIN players p ON p.id = {player_id_col}
        WHERE {phase_filter}
        {filt.and_clause}
        {player_clause}
        GROUP BY p.id, p.name, p.unique_name
        HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 60
        ORDER BY strike_rate DESC
        LIMIT ?
        """
    else:
        sql = f"""
        SELECT
            COALESCE(p.unique_name, p.name) AS player,
            p.id AS player_id,
            COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) AS balls,
            SUM(d.runs_total) AS runs_conceded,
            COUNT(*) FILTER (
                WHERE d.wicket_kind IS NOT NULL
                  AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
            ) AS wickets,
            ROUND(
                SUM(d.runs_total)::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_kind IS NOT NULL
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                2
            ) AS average,
            ROUND(
                6.0 * SUM(d.runs_total)
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                2
            ) AS economy,
            ROUND(
                COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides'))::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_kind IS NOT NULL
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                1
            ) AS strike_rate_bowling,
            ROUND(
                100.0 * COUNT(*) FILTER (WHERE d.runs_total = 0 AND (d.extras_type IS NULL OR d.extras_type NOT IN ('wides', 'noballs')))
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                1
            ) AS dot_ball_pct
        FROM deliveries d
        JOIN matches m ON m.id = d.match_id
        JOIN players p ON p.id = {player_id_col}
        WHERE {phase_filter}
        {filt.and_clause}
        {player_clause}
        GROUP BY p.id, p.name, p.unique_name
        HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 60
        ORDER BY economy ASC
        LIMIT ?
        """

    params = [*filt.params, *player_params, limit]
    rows = query(sql, params)

    if not rows:
        return [{"info": f"No {phase} {perspective} data found for the given filters."}]

    return rows


@phase_tools.tool()
def get_situational_stats(
    situation: Annotated[Literal["chasing", "setting", "pressure"], "Match situation type"],
    player_name: Annotated[str, "Player name (partial ILIKE match)"],
    perspective: Annotated[Literal["batting", "bowling"], "Batting or bowling stats"] = "batting",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict:
    """How does a player perform when chasing vs setting? Under pressure?
    Situational stats for chasing, setting a target, or pressure situations."""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    # Build situation filter
    if situation == "chasing":
        # Batting in the last innings with a target set
        situation_clause = """
        AND (
            (m.match_type IN ('ODI', 'ODM', 'T20', 'IT20') AND i.innings_number = 2)
            OR (m.match_type IN ('Test', 'MDM') AND i.innings_number = 4)
        )
        AND i.target_runs IS NOT NULL
        """
    elif situation == "setting":
        situation_clause = """
        AND i.innings_number = 1
        """
    else:  # pressure
        # Wickets >= 3 fallen AND team scoring below 4 rpo at that point
        # Approximation: use fall_of_wickets to identify pressure situations
        situation_clause = """
        AND EXISTS (
            SELECT 1 FROM fall_of_wickets fow
            WHERE fow.innings_id = i.id
              AND fow.wicket_number >= 3
              AND fow.runs_at_fall < fow.overs_at_fall * 4.0
        )
        """

    player_id_col = "d.batter_id" if perspective == "batting" else "d.bowler_id"

    if perspective == "batting":
        sql = f"""
        SELECT
            COALESCE(p.unique_name, p.name) AS player,
            p.id AS player_id,
            '{situation}' AS situation,
            COUNT(DISTINCT d.match_id) AS matches,
            COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) AS balls,
            SUM(d.runs_batter) AS runs,
            COUNT(*) FILTER (
                WHERE d.wicket_player_out_id = d.batter_id
                  AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
            ) AS dismissals,
            ROUND(
                SUM(d.runs_batter)::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_player_out_id = d.batter_id
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                2
            ) AS average,
            ROUND(
                100.0 * SUM(d.runs_batter)
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                2
            ) AS strike_rate,
            COUNT(*) FILTER (WHERE d.runs_batter IN (4, 6)) AS boundaries
        FROM deliveries d
        JOIN innings i ON i.id = d.innings_id
        JOIN matches m ON m.id = d.match_id
        JOIN players p ON p.id = {player_id_col}
        WHERE (p.name ILIKE ? OR p.unique_name ILIKE ?)
        {situation_clause}
        {filt.and_clause}
        GROUP BY p.id, p.name, p.unique_name
        """
    else:
        sql = f"""
        SELECT
            COALESCE(p.unique_name, p.name) AS player,
            p.id AS player_id,
            '{situation}' AS situation,
            COUNT(DISTINCT d.match_id) AS matches,
            COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) AS balls,
            SUM(d.runs_total) AS runs_conceded,
            COUNT(*) FILTER (
                WHERE d.wicket_kind IS NOT NULL
                  AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
            ) AS wickets,
            ROUND(
                SUM(d.runs_total)::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_kind IS NOT NULL
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                2
            ) AS average,
            ROUND(
                6.0 * SUM(d.runs_total)
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                2
            ) AS economy
        FROM deliveries d
        JOIN innings i ON i.id = d.innings_id
        JOIN matches m ON m.id = d.match_id
        JOIN players p ON p.id = {player_id_col}
        WHERE (p.name ILIKE ? OR p.unique_name ILIKE ?)
        {situation_clause}
        {filt.and_clause}
        GROUP BY p.id, p.name, p.unique_name
        """

    params = [f"%{player_name}%", f"%{player_name}%", *filt.params]
    rows = query(sql, params)

    if not rows:
        return {
            "player": player_name,
            "situation": situation,
            "info": "No data found for these filters.",
        }

    return rows[0]
