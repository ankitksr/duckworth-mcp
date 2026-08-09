"""Batter vs bowler matchup tools.

How does a batter perform against a specific bowler? Who dominates a matchup?
What are the style-based strengths and weaknesses?
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

matchup_tools = FastMCP("matchup-tools")


@matchup_tools.tool()
def get_matchup(
    batter_name: Annotated[str | None, "Batter name (partial ILIKE match)"] = None,
    bowler_name: Annotated[str | None, "Bowler name (partial ILIKE match)"] = None,
    perspective: Annotated[Literal["batter", "bowler"], "View from batter or bowler side"] = "batter",
    min_balls: Annotated[int, "Minimum balls faced to qualify"] = 6,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict]:
    """How does a batter perform against a specific bowler? Who are a batter's toughest bowlers?
    Who does a bowler dominate? Three modes: specific matchup, one-vs-all, or leaderboard."""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    # Build player filters (inside CTE where pb/pw aliases exist)
    player_clauses: list[str] = []
    player_params: list[str] = []

    if batter_name:
        player_clauses.append("(pb.name ILIKE ? OR pb.unique_name ILIKE ?)")
        player_params.extend([f"%{batter_name}%", f"%{batter_name}%"])
    if bowler_name:
        player_clauses.append("(pw.name ILIKE ? OR pw.unique_name ILIKE ?)")
        player_params.extend([f"%{bowler_name}%", f"%{bowler_name}%"])

    player_where = ""
    if player_clauses:
        player_where = "AND " + " AND ".join(player_clauses)

    # Group by the "other" dimension or both (use CTE column names)
    if batter_name and bowler_name or batter_name or bowler_name:
        group_cols = "batter_id, batter, bowler_id, bowler"
        select_cols = "batter, batter_id, bowler, bowler_id"
    else:
        # Leaderboard mode: aggregate by batter or bowler
        if perspective == "batter":
            group_cols = "batter_id, batter"
            select_cols = "batter, batter_id, 'all' AS bowler, NULL AS bowler_id"
        else:
            group_cols = "bowler_id, bowler"
            select_cols = "'all' AS batter, NULL AS batter_id, bowler, bowler_id"

    order_col = "strike_rate DESC" if perspective == "batter" else "average ASC"

    sql = f"""
    WITH matchup_data AS (
        SELECT
            COALESCE(pb.unique_name, pb.name) AS batter,
            pb.id AS batter_id,
            COALESCE(pw.unique_name, pw.name) AS bowler,
            pw.id AS bowler_id,
            d.runs_batter,
            d.runs_total,
            d.wicket_kind,
            d.wicket_player_out_id,
            d.extras_type
        FROM deliveries d
        JOIN matches m ON m.id = d.match_id
        JOIN players pb ON pb.id = d.batter_id
        JOIN players pw ON pw.id = d.bowler_id
        WHERE 1=1
        {filt.and_clause}
        {player_where}
    )
    SELECT
        {select_cols},
        COUNT(*) FILTER (WHERE extras_type IS NULL OR extras_type NOT IN ('wides')) AS balls,
        SUM(runs_batter) AS runs,
        COUNT(*) FILTER (WHERE wicket_player_out_id = batter_id AND wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')) AS dismissals,
        ROUND(
            SUM(runs_batter)::DOUBLE
            / NULLIF(COUNT(*) FILTER (WHERE wicket_player_out_id = batter_id AND wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')), 0),
            2
        ) AS average,
        ROUND(
            100.0 * SUM(runs_batter)
            / NULLIF(COUNT(*) FILTER (WHERE extras_type IS NULL OR extras_type NOT IN ('wides')), 0),
            2
        ) AS strike_rate,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE runs_batter = 0 AND (extras_type IS NULL OR extras_type NOT IN ('wides', 'noballs')))
            / NULLIF(COUNT(*) FILTER (WHERE extras_type IS NULL OR extras_type NOT IN ('wides')), 0),
            1
        ) AS dot_ball_pct,
        ROUND(
            100.0 * COUNT(*) FILTER (WHERE runs_batter IN (4, 6))
            / NULLIF(COUNT(*) FILTER (WHERE extras_type IS NULL OR extras_type NOT IN ('wides')), 0),
            1
        ) AS boundary_pct
    FROM matchup_data
    GROUP BY {group_cols}
    HAVING COUNT(*) FILTER (WHERE extras_type IS NULL OR extras_type NOT IN ('wides')) >= ?
    ORDER BY {order_col}
    LIMIT ?
    """
    params = [*filt.params, *player_params, min_balls, limit]
    rows = query(sql, params)

    if not rows:
        return [{"info": "No matchup data found. Try broader filters or lower min_balls."}]

    return rows


@matchup_tools.tool()
def get_style_matchup(
    player_name: Annotated[str, "Player name (partial ILIKE match)"],
    perspective: Annotated[
        Literal["batting", "bowling"],
        "Batting = group by bowler style; Bowling = group by batter hand",
    ] = "batting",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> list[dict]:
    """How does a batter perform against pace vs spin? Left-arm vs right-arm?
    How does a bowler perform against left-handers vs right-handers?"""
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    if perspective == "batting":
        # Batter vs bowling styles
        sql = f"""
        SELECT
            COALESCE(pw.bowling_style, 'Unknown') AS bowling_style,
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
        JOIN players pb ON pb.id = d.batter_id
        JOIN players pw ON pw.id = d.bowler_id
        WHERE (pb.name ILIKE ? OR pb.unique_name ILIKE ?)
        {filt.and_clause}
        GROUP BY pw.bowling_style
        HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 6
        ORDER BY balls DESC
        """
    else:
        # Bowler vs batting hands
        sql = f"""
        SELECT
            COALESCE(pb.batting_hand, 'Unknown') AS batting_hand,
            COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) AS balls,
            SUM(d.runs_batter) AS runs_conceded,
            COUNT(*) FILTER (
                WHERE d.wicket_kind IS NOT NULL
                  AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
            ) AS wickets,
            ROUND(
                SUM(d.runs_batter)::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_kind IS NOT NULL
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                2
            ) AS average,
            ROUND(
                100.0 * SUM(d.runs_batter)
                / NULLIF(COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')), 0),
                2
            ) AS strike_rate_conceded,
            ROUND(
                COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides'))::DOUBLE
                / NULLIF(COUNT(*) FILTER (
                    WHERE d.wicket_kind IS NOT NULL
                      AND d.wicket_kind NOT IN ('run out', 'retired hurt', 'retired not out', 'obstructing the field')
                ), 0),
                1
            ) AS balls_per_wicket
        FROM deliveries d
        JOIN matches m ON m.id = d.match_id
        JOIN players pb ON pb.id = d.batter_id
        JOIN players pw ON pw.id = d.bowler_id
        WHERE (pw.name ILIKE ? OR pw.unique_name ILIKE ?)
        {filt.and_clause}
        GROUP BY pb.batting_hand
        HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 6
        ORDER BY balls DESC
        """

    params = [f"%{player_name}%", f"%{player_name}%", *filt.params]
    rows = query(sql, params)

    if not rows:
        return [{"info": f"No style matchup data found for '{player_name}'."}]

    return rows


@matchup_tools.tool()
def get_pace_vs_spin(
    batter_id: Annotated[str, "Player ID of the batter"],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: batter's team"] = None,
    opposition: Annotated[str | None, "Filter: opposition team"] = None,
    venue: Annotated[str | None, "Filter: venue name (partial ILIKE match)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> list[dict]:
    """How does a batter perform against pace vs spin bowling?

    Returns aggregate batting stats (balls, runs, dismissals, strike rate, average,
    dot ball %, boundary %) grouped by broad bowling type (Pace / Spin), with a
    secondary breakdown by bowling arm style (e.g. Right-arm Pace, Left-arm Spin).
    """
    f = MatchFilters(
        match_type=match_type,
        gender=gender,
        team=team,
        opposition=opposition,
        venue=venue,
        date_from=date_from,
        date_to=date_to,
    )
    filt = build_match_filters(f)

    base_from = f"""
        FROM deliveries d
        JOIN matches m ON m.id = d.match_id
        JOIN players pw ON pw.id = d.bowler_id
        WHERE d.batter_id = ?
        {filt.and_clause}
    """

    stats_select = """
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
    """

    # Primary: group by broad bowling style (Pace / Spin)
    broad_sql = f"""
    SELECT
        COALESCE(pw.bowling_style_broad, 'Unknown') AS bowling_style_broad,
        {stats_select}
    {base_from}
    GROUP BY pw.bowling_style_broad
    HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 1
    ORDER BY balls DESC
    """

    # Secondary: breakdown by bowling arm style (4 categories)
    arm_sql = f"""
    SELECT
        COALESCE(pw.bowling_style_arm, 'Unknown') AS bowling_style_arm,
        {stats_select}
    {base_from}
    GROUP BY pw.bowling_style_arm
    HAVING COUNT(*) FILTER (WHERE d.extras_type IS NULL OR d.extras_type NOT IN ('wides')) >= 1
    ORDER BY balls DESC
    """

    params = [batter_id, *filt.params]
    broad_rows = query(broad_sql, params)
    arm_rows = query(arm_sql, params)

    if not broad_rows:
        return [{"info": "No pace vs spin data found for this batter. Check the batter_id or try broader filters."}]

    return [
        {"pace_vs_spin": broad_rows, "by_bowling_arm": arm_rows},
    ]
