"""Innings progression tools.

How did the scoring unfold over by over? What was the run rate at each stage?
When did wickets fall during an innings?
"""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one

progression_tools = FastMCP("progression-tools")


@progression_tools.tool()
def get_innings_progression(
    match_id: Annotated[str, "Cricsheet match ID"],
    innings_number: Annotated[int, "Innings number (1-based)"] = 1,
) -> dict[str, Any]:
    """How did the innings unfold over by over? Run rate, wickets, and key batters at each stage."""
    innings_id = f"{match_id}-{innings_number}"

    # Get innings metadata
    innings_info = query_one(
        """
        SELECT
            i.id,
            i.batting_team,
            i.bowling_team,
            i.total_runs,
            i.total_wickets,
            i.total_overs,
            i.target_runs,
            m.match_type,
            m.venue,
            m.start_date
        FROM innings i
        JOIN matches m ON m.id = i.match_id
        WHERE i.id = ?
        """,
        [innings_id],
    )

    if not innings_info:
        return {
            "match_id": match_id,
            "innings_number": innings_number,
            "info": "Innings not found.",
        }

    # Over-by-over breakdown
    overs = query(
        """
        WITH over_data AS (
            SELECT
                d.over_number,
                SUM(d.runs_total) AS runs_in_over,
                COUNT(*) FILTER (WHERE d.wicket_kind IS NOT NULL) AS wickets_in_over,
                string_agg(DISTINCT d.batter, ', ') AS batters,
                string_agg(DISTINCT d.bowler, ', ') AS bowlers,
                COUNT(*) FILTER (WHERE d.runs_batter IN (4, 6)) AS boundaries,
                COUNT(*) FILTER (WHERE d.runs_total = 0 AND (d.extras_type IS NULL OR d.extras_type NOT IN ('wides', 'noballs'))) AS dots,
                string_agg(
                    CASE WHEN d.wicket_kind IS NOT NULL
                        THEN d.wicket_player_out || ' (' || d.wicket_kind || ')'
                        ELSE NULL
                    END, ', '
                ) FILTER (WHERE d.wicket_kind IS NOT NULL) AS wicket_details
            FROM deliveries d
            WHERE d.innings_id = ?
            GROUP BY d.over_number
        )
        SELECT
            over_number,
            runs_in_over,
            wickets_in_over,
            batters,
            bowlers,
            boundaries,
            dots,
            wicket_details,
            SUM(runs_in_over) OVER (ORDER BY over_number) AS cumulative_runs,
            SUM(wickets_in_over) OVER (ORDER BY over_number) AS cumulative_wickets,
            ROUND(
                SUM(runs_in_over) OVER (ORDER BY over_number)::DOUBLE
                / (over_number + 1),
                2
            ) AS run_rate
        FROM over_data
        ORDER BY over_number
        """,
        [innings_id],
    )

    return {
        "match_id": match_id,
        "innings_number": innings_number,
        "batting_team": innings_info["batting_team"],
        "bowling_team": innings_info["bowling_team"],
        "total_runs": innings_info["total_runs"],
        "total_wickets": innings_info["total_wickets"],
        "total_overs": innings_info["total_overs"],
        "target_runs": innings_info["target_runs"],
        "match_type": innings_info["match_type"],
        "venue": innings_info["venue"],
        "start_date": str(innings_info["start_date"]) if innings_info["start_date"] else None,
        "overs": overs,
    }
