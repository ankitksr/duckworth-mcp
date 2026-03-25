"""DRS review analysis: usage stats, success rates, and leaderboards."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

drs_tools = FastMCP("drs-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None = None,
    gender: str | None = None,
    season: str | None = None,
    event_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> MatchFilters:
    return MatchFilters(
        match_type=match_type,
        gender=gender,
        season=season,
        event_name=event_name,
        date_from=date_from,
        date_to=date_to,
    )


def _resolve_player_id(player_name: str) -> str | None:
    from duckworth_mcp.db import query_one

    row = query_one("SELECT id FROM players WHERE name ILIKE ?", [player_name])
    if row:
        return row["id"]
    rows = query(
        "SELECT id FROM players WHERE name ILIKE ? ORDER BY name LIMIT 1",
        [f"%{player_name}%"],
    )
    return rows[0]["id"] if rows else None


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@drs_tools.tool()
def get_drs_stats(
    team: Annotated[str | None, "Filter: reviewing team"] = None,
    player_name: Annotated[str | None, "Filter: batter or bowler involved in the review"] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> list[dict[str, Any]]:
    """How effective are DRS reviews? Usage stats including total reviews, success rate, and umpire's call percentage.

    Groups by team (or player if specified). Shows total reviews, overturned count,
    umpire's call count, and success rate percentages.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    extra_clauses: list[str] = []
    extra_params: list[Any] = []

    if team:
        extra_clauses.append("dr.reviewing_team = ?")
        extra_params.append(team)

    if player_name:
        pid = _resolve_player_id(player_name)
        if not pid:
            return [{"error": f"Player '{player_name}' not found"}]
        extra_clauses.append("(dr.batter_id = ? OR dr.bowler_id = ?)")
        extra_params.extend([pid, pid])

    extra_where = ""
    if extra_clauses:
        extra_where = "AND " + " AND ".join(extra_clauses)

    # Group by team if no player specified, otherwise aggregate for the player
    if player_name:
        pid_val = _resolve_player_id(player_name)
        # Resolve the display name for the player
        name_row = query_one("SELECT name FROM players WHERE id = ?", [pid_val])
        display_name = name_row["name"] if name_row else player_name

        group_sql = f"""
        SELECT
            ? AS player,
            COUNT(*) AS total_reviews,
            COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
            COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
            COUNT(*) FILTER (WHERE dr.review_result = 'struck_down') AS struck_down,
            ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'overturned') / NULLIF(COUNT(*), 0), 1) AS success_rate_pct,
            ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') / NULLIF(COUNT(*), 0), 1) AS umpires_call_pct
        FROM drs_reviews dr
        JOIN matches m ON m.id = dr.match_id
        WHERE 1=1 {f.and_clause} {extra_where}
        ORDER BY total_reviews DESC
        """
        rows = query(group_sql, [display_name, *f.params, *extra_params])
    else:
        rows = query(
            f"""
            SELECT
                dr.reviewing_team AS team,
                COUNT(*) AS total_reviews,
                COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
                COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
                COUNT(*) FILTER (WHERE dr.review_result = 'struck_down') AS struck_down,
                ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'overturned') / NULLIF(COUNT(*), 0), 1) AS success_rate_pct,
                ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') / NULLIF(COUNT(*), 0), 1) AS umpires_call_pct
            FROM drs_reviews dr
            JOIN matches m ON m.id = dr.match_id
            WHERE 1=1 {f.and_clause} {extra_where}
            GROUP BY dr.reviewing_team
            ORDER BY total_reviews DESC
            """,
            [*f.params, *extra_params],
        )

    if not rows:
        return [{"info": "No DRS review data found for the given filters"}]
    return rows


@drs_tools.tool()
def get_drs_records(
    record_type: Annotated[
        Literal["most_reviews", "best_success_rate", "most_overturned", "most_umpires_call"],
        "Type of DRS leaderboard",
    ],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    limit: Annotated[int, "Number of records to return"] = 10,
) -> list[dict[str, Any]]:
    """Which teams use DRS most effectively? DRS leaderboards by team.

    Rankings for most reviews taken, best success rate, most overturned
    decisions, and most umpire's call outcomes.
    """
    f = build_match_filters(
        _build_filters(match_type=match_type, gender=gender),
    )

    order_map = {
        "most_reviews": "total_reviews DESC",
        "best_success_rate": "success_rate_pct DESC NULLS LAST",
        "most_overturned": "overturned DESC",
        "most_umpires_call": "umpires_call DESC",
    }
    order_by = order_map[record_type]

    # Minimum reviews threshold for success rate
    having = "HAVING COUNT(*) >= 10" if record_type == "best_success_rate" else ""

    rows = query(
        f"""
        SELECT
            dr.reviewing_team AS team,
            COUNT(*) AS total_reviews,
            COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
            COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
            COUNT(*) FILTER (WHERE dr.review_result = 'struck_down') AS struck_down,
            ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'overturned') / NULLIF(COUNT(*), 0), 1) AS success_rate_pct,
            ROUND(100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') / NULLIF(COUNT(*), 0), 1) AS umpires_call_pct
        FROM drs_reviews dr
        JOIN matches m ON m.id = dr.match_id
        WHERE 1=1 {f.and_clause}
        GROUP BY dr.reviewing_team
        {having}
        ORDER BY {order_by}
        LIMIT ?
        """,
        [*f.params, limit],
    )
    if not rows:
        return [{"info": f"No DRS records found for {record_type}"}]
    return rows


@drs_tools.tool()
def get_umpire_accuracy(
    umpire_name: Annotated[str | None, "Specific umpire name (partial match). If None, returns a leaderboard."] = None,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    min_reviews: Annotated[int, "Minimum DRS reviews against umpire to qualify"] = 10,
    limit: Annotated[int, "Number of records to return"] = 20,
) -> list[dict[str, Any]]:
    """Umpire decision accuracy based on DRS outcomes.

    Shows how often each umpire's original decision is confirmed (upheld or
    umpire's call) versus overturned.  When a specific umpire is given, also
    breaks down results by review type (lbw, caught, etc.) and by reviewing
    team.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    umpire_clause = ""
    umpire_params: list[Any] = []
    if umpire_name:
        umpire_clause = "AND dr.umpire ILIKE ?"
        umpire_params.append(f"%{umpire_name}%")

    # --- Main leaderboard / single-umpire summary ---
    rows = query(
        f"""
        SELECT
            dr.umpire,
            COUNT(*) AS total_reviews,
            COUNT(*) FILTER (WHERE dr.review_result = 'upheld') AS upheld,
            COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
            COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
            ROUND(
                100.0 * (
                    COUNT(*) FILTER (WHERE dr.review_result = 'upheld')
                    + COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call')
                ) / NULLIF(COUNT(*), 0),
                1,
            ) AS accuracy_pct,
            ROUND(
                100.0 * COUNT(*) FILTER (WHERE dr.review_result = 'overturned')
                / NULLIF(COUNT(*), 0),
                1,
            ) AS overturn_rate_pct
        FROM drs_reviews dr
        JOIN matches m ON m.id = dr.match_id
        WHERE dr.umpire IS NOT NULL
            {f.and_clause}
            {umpire_clause}
        GROUP BY dr.umpire
        HAVING COUNT(*) >= ?
        ORDER BY accuracy_pct DESC, total_reviews DESC
        LIMIT ?
        """,
        [*f.params, *umpire_params, min_reviews, limit],
    )

    if not rows:
        return [{"info": "No umpire accuracy data found for the given filters"}]

    # If a specific umpire was requested, enrich with breakdowns
    if umpire_name:
        matched_umpires = [r["umpire"] for r in rows]

        # Breakdown by review_type
        placeholders = ", ".join(["?"] * len(matched_umpires))
        by_type = query(
            f"""
            SELECT
                dr.umpire,
                dr.review_type,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE dr.review_result = 'upheld') AS upheld,
                COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
                COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
                ROUND(
                    100.0 * (
                        COUNT(*) FILTER (WHERE dr.review_result = 'upheld')
                        + COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call')
                    ) / NULLIF(COUNT(*), 0),
                    1,
                ) AS accuracy_pct
            FROM drs_reviews dr
            JOIN matches m ON m.id = dr.match_id
            WHERE dr.umpire IN ({placeholders})
                {f.and_clause}
            GROUP BY dr.umpire, dr.review_type
            ORDER BY dr.umpire, total DESC
            """,
            [*matched_umpires, *f.params],
        )

        # Breakdown by reviewing_team
        by_team = query(
            f"""
            SELECT
                dr.umpire,
                dr.reviewing_team,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE dr.review_result = 'upheld') AS upheld,
                COUNT(*) FILTER (WHERE dr.review_result = 'overturned') AS overturned,
                COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call') AS umpires_call,
                ROUND(
                    100.0 * (
                        COUNT(*) FILTER (WHERE dr.review_result = 'upheld')
                        + COUNT(*) FILTER (WHERE dr.review_result = 'umpires_call')
                    ) / NULLIF(COUNT(*), 0),
                    1,
                ) AS accuracy_pct
            FROM drs_reviews dr
            JOIN matches m ON m.id = dr.match_id
            WHERE dr.umpire IN ({placeholders})
                {f.and_clause}
            GROUP BY dr.umpire, dr.reviewing_team
            ORDER BY dr.umpire, total DESC
            """,
            [*matched_umpires, *f.params],
        )

        return [
            {
                "summary": rows,
                "by_review_type": by_type,
                "by_reviewing_team": by_team,
            }
        ]

    return rows
