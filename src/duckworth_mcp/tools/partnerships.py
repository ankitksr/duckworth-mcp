"""Partnership analysis: highest stands, records by wicket, most prolific pairs."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP

from duckworth_mcp.db import query
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

partnership_tools = FastMCP("partnership-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None = None,
    gender: str | None = None,
    team: str | None = None,
    opposition: str | None = None,
    venue: str | None = None,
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


@partnership_tools.tool()
def get_partnerships(
    player_name: Annotated[str | None, "Filter to partnerships involving this player"] = None,
    wicket_number: Annotated[int | None, "Filter to a specific wicket number (1-10)"] = None,
    min_runs: Annotated[int, "Minimum partnership runs to include"] = 50,
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    venue: Annotated[str | None, "Filter: venue (partial)"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
    limit: Annotated[int, "Maximum results to return"] = 20,
) -> list[dict[str, Any]]:
    """What are the highest partnerships? Find top batting partnerships by runs.

    Filter by player, wicket number, minimum runs, and standard match filters.
    Returns both batters' names, runs, balls, whether unbroken, and match context.
    """
    f = build_match_filters(
        _build_filters(
            match_type=match_type,
            gender=gender,
            team=team,
            opposition=opposition,
            venue=venue,
            season=season,
            event_name=event_name,
            date_from=date_from,
            date_to=date_to,
        ),
    )

    extra_clauses: list[str] = []
    extra_params: list[Any] = []

    if player_name:
        pid = _resolve_player_id(player_name)
        if not pid:
            return [{"error": f"Player '{player_name}' not found"}]
        extra_clauses.append("(pt.batter1_id = ? OR pt.batter2_id = ?)")
        extra_params.extend([pid, pid])

    if wicket_number is not None:
        extra_clauses.append("pt.wicket_number = ?")
        extra_params.append(wicket_number)

    extra_clauses.append("pt.runs >= ?")
    extra_params.append(min_runs)

    extra_sql = " AND ".join(extra_clauses)
    extra_where = f"AND {extra_sql}" if extra_sql else ""

    rows = query(
        f"""
        SELECT
            p1.name AS batter1,
            p2.name AS batter2,
            pt.wicket_number,
            pt.runs,
            pt.balls,
            pt.is_unbroken,
            i.batting_team AS team,
            m.start_date,
            m.venue,
            m.event_name AS series,
            m.team1,
            m.team2
        FROM partnerships pt
        JOIN innings i ON i.id = pt.innings_id
        JOIN matches m ON m.id = pt.match_id
        JOIN players p1 ON p1.id = pt.batter1_id
        JOIN players p2 ON p2.id = pt.batter2_id
        WHERE 1=1 {f.and_clause} {extra_where}
        ORDER BY pt.runs DESC
        LIMIT ?
        """,
        [*f.params, *extra_params, limit],
    )
    if not rows:
        return [{"info": "No partnerships found matching the given criteria"}]
    return rows


@partnership_tools.tool()
def get_partnership_records(
    record_type: Annotated[
        Literal[
            "highest_by_wicket", "highest_overall", "most_century_stands", "most_prolific_pair"
        ],
        "Type of partnership record",
    ],
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    limit: Annotated[int, "Number of records to return"] = 10,
) -> list[dict[str, Any]]:
    """What are the all-time partnership records? Highest by wicket, most century stands, or most prolific pairs.

    "highest_by_wicket" returns the best partnership for each wicket position.
    "most_prolific_pair" shows pairs with the most combined runs across all matches.
    """
    f = build_match_filters(
        _build_filters(match_type=match_type, gender=gender),
    )

    if record_type == "highest_by_wicket":
        rows = query(
            f"""
            WITH ranked AS (
                SELECT
                    pt.wicket_number,
                    p1.name AS batter1,
                    p2.name AS batter2,
                    pt.runs,
                    pt.balls,
                    pt.is_unbroken,
                    m.start_date,
                    m.venue,
                    ROW_NUMBER() OVER (PARTITION BY pt.wicket_number ORDER BY pt.runs DESC) AS rn
                FROM partnerships pt
                JOIN matches m ON m.id = pt.match_id
                JOIN players p1 ON p1.id = pt.batter1_id
                JOIN players p2 ON p2.id = pt.batter2_id
                WHERE 1=1 {f.and_clause}
            )
            SELECT wicket_number, batter1, batter2, runs, balls, is_unbroken, start_date, venue
            FROM ranked
            WHERE rn <= ?
            ORDER BY wicket_number, runs DESC
            """,
            [*f.params, limit],
        )
        return rows if rows else [{"info": "No partnership records found"}]

    elif record_type == "highest_overall":
        rows = query(
            f"""
            SELECT
                p1.name AS batter1,
                p2.name AS batter2,
                pt.wicket_number,
                pt.runs,
                pt.balls,
                pt.is_unbroken,
                m.start_date,
                m.venue,
                m.event_name AS series
            FROM partnerships pt
            JOIN matches m ON m.id = pt.match_id
            JOIN players p1 ON p1.id = pt.batter1_id
            JOIN players p2 ON p2.id = pt.batter2_id
            WHERE 1=1 {f.and_clause}
            ORDER BY pt.runs DESC
            LIMIT ?
            """,
            [*f.params, limit],
        )
        return rows if rows else [{"info": "No partnership records found"}]

    elif record_type == "most_century_stands":
        rows = query(
            f"""
            SELECT
                p1.name AS batter1,
                p2.name AS batter2,
                COUNT(*) AS century_stands,
                SUM(pt.runs) AS total_runs,
                MAX(pt.runs) AS best_stand
            FROM partnerships pt
            JOIN matches m ON m.id = pt.match_id
            JOIN players p1 ON p1.id = pt.batter1_id
            JOIN players p2 ON p2.id = pt.batter2_id
            WHERE pt.runs >= 100 {f.and_clause}
            GROUP BY pt.batter1_id, pt.batter2_id, p1.name, p2.name
            ORDER BY century_stands DESC, total_runs DESC
            LIMIT ?
            """,
            [*f.params, limit],
        )
        return rows if rows else [{"info": "No century partnerships found"}]

    else:  # most_prolific_pair
        rows = query(
            f"""
            SELECT
                p1.name AS batter1,
                p2.name AS batter2,
                COUNT(*) AS partnerships,
                SUM(pt.runs) AS total_runs,
                ROUND(AVG(pt.runs)::DOUBLE, 1) AS avg_runs,
                MAX(pt.runs) AS best_stand,
                SUM(CASE WHEN pt.runs >= 100 THEN 1 ELSE 0 END) AS century_stands,
                SUM(CASE WHEN pt.runs >= 50 THEN 1 ELSE 0 END) AS fifty_plus_stands
            FROM partnerships pt
            JOIN matches m ON m.id = pt.match_id
            JOIN players p1 ON p1.id = pt.batter1_id
            JOIN players p2 ON p2.id = pt.batter2_id
            WHERE 1=1 {f.and_clause}
            GROUP BY pt.batter1_id, pt.batter2_id, p1.name, p2.name
            HAVING COUNT(*) >= 3
            ORDER BY total_runs DESC
            LIMIT ?
            """,
            [*f.params, limit],
        )
        return rows if rows else [{"info": "No prolific pairs found"}]
