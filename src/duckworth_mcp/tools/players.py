"""Player search, career stats, comparisons, and season breakdowns."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP

from duckworth_mcp.db import query, query_one
from duckworth_mcp.queries.filters import MatchFilters, build_match_filters

player_tools = FastMCP("player-tools")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_filters(
    match_type: str | None,
    gender: str | None,
    team: str | None,
    opposition: str | None,
    venue: str | None,
    city: str | None,
    season: str | None,
    event_name: str | None,
    date_from: str | None,
    date_to: str | None,
) -> MatchFilters:
    return MatchFilters(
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


def _resolve_player_id(player_name: str) -> dict[str, Any] | None:
    """Find player by exact or fuzzy name match, return row or None."""
    row = query_one("SELECT * FROM players WHERE name ILIKE ?", [player_name])
    if row:
        return row
    # Fallback: partial match, pick first
    rows = query(
        "SELECT * FROM players WHERE name ILIKE ? ORDER BY name LIMIT 1",
        [f"%{player_name}%"],
    )
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@player_tools.tool()
def search_players(
    query_str: Annotated[str, "Name (or partial name) to search for"],
    limit: Annotated[int, "Maximum results to return"] = 10,
) -> list[dict[str, Any]]:
    """Who is a player? Search cricketers by name.

    Use this to find a player's ID, country, batting hand, bowling style, or
    playing role. Accepts partial names (e.g. 'Kohli', 'AB de').
    """
    rows = query(
        """
        SELECT id, name, batting_hand, bowling_style, playing_role, country,
               cricinfo_id, cricbuzz_id, unique_name
        FROM players
        WHERE name ILIKE ?
        ORDER BY name
        LIMIT ?
        """,
        [f"%{query_str}%", limit],
    )
    if not rows:
        return [{"error": f"No players found matching '{query_str}'"}]
    return rows


@player_tools.tool()
def get_player_stats(
    player_name: Annotated[str, "Player name (or partial match)"],
    perspective: Annotated[
        Literal["batting", "bowling"],
        "Whether to return batting or bowling stats",
    ] = "batting",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team the player played for"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    venue: Annotated[str | None, "Filter: venue name (partial)"] = None,
    city: Annotated[str | None, "Filter: city name (partial)"] = None,
    season: Annotated[str | None, "Filter: season string e.g. '2023/24'"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series name (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict[str, Any]:
    """What are a player's career stats? Get batting or bowling aggregates.

    Returns totals, averages, strike rates, milestones, and best performances
    across all matches (or filtered by format, opposition, venue, date range).
    """
    player = _resolve_player_id(player_name)
    if not player:
        return {"error": f"Player '{player_name}' not found"}

    pid = player["id"]
    f = build_match_filters(
        _build_filters(
            match_type,
            gender,
            team,
            opposition,
            venue,
            city,
            season,
            event_name,
            date_from,
            date_to,
        ),
    )

    if perspective == "batting":
        row = query_one(
            f"""
            SELECT
                COUNT(DISTINCT bs.match_id) AS matches,
                COUNT(*) AS innings,
                SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END) AS not_outs,
                SUM(bs.runs) AS runs,
                MAX(CASE WHEN bs.not_out THEN CONCAT(bs.runs::VARCHAR, '*')
                         ELSE bs.runs::VARCHAR END) AS high_score_raw,
                MAX(bs.runs) AS hs_numeric,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(SUM(bs.balls_faced), 0) * 100, 2) AS strike_rate,
                SUM(bs.balls_faced) AS balls_faced,
                SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties,
                SUM(bs.fours) AS fours,
                SUM(bs.sixes) AS sixes,
                SUM(CASE WHEN bs.runs = 0 AND NOT bs.not_out THEN 1 ELSE 0 END) AS ducks
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            WHERE bs.player_id = ? {f.and_clause}
            """,
            [pid, *f.params],
        )
        if not row or row["innings"] == 0:
            return {
                "player": player["name"],
                "perspective": "batting",
                "error": "No batting innings found",
            }

        # Compute proper HS display (need separate query for correctness)
        hs_row = query_one(
            f"""
            SELECT bs.runs, bs.not_out
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            WHERE bs.player_id = ? {f.and_clause}
            ORDER BY bs.runs DESC, bs.not_out DESC
            LIMIT 1
            """,
            [pid, *f.params],
        )
        hs_display = "N/A"
        if hs_row:
            hs_display = f"{hs_row['runs']}{'*' if hs_row['not_out'] else ''}"

        row["high_score"] = hs_display
        del row["high_score_raw"]
        del row["hs_numeric"]
        return {"player": player["name"], "perspective": "batting", "stats": row}

    # Bowling
    row = query_one(
        f"""
        SELECT
            COUNT(DISTINCT bw.match_id) AS matches,
            COUNT(*) AS innings,
            ROUND(SUM(bw.overs)::DOUBLE, 1) AS overs,
            SUM(bw.maidens) AS maidens,
            SUM(bw.runs_conceded) AS runs,
            SUM(bw.wickets) AS wickets,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average,
            ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10)) / 6.0, 0), 2) AS economy,
            ROUND(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10))::DOUBLE / NULLIF(SUM(bw.wickets), 0), 1) AS strike_rate,
            SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls,
            ROUND(SUM(bw.dot_balls)::DOUBLE / NULLIF(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10)), 0) * 100, 1) AS dot_ball_pct
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        WHERE bw.player_id = ? {f.and_clause}
        """,
        [pid, *f.params],
    )
    if not row or row["innings"] == 0:
        return {
            "player": player["name"],
            "perspective": "bowling",
            "error": "No bowling innings found",
        }

    # Best bowling
    bb_row = query_one(
        f"""
        SELECT bw.wickets, bw.runs_conceded
        FROM bowling_scorecard bw
        JOIN matches m ON m.id = bw.match_id
        WHERE bw.player_id = ? {f.and_clause}
        ORDER BY bw.wickets DESC, bw.runs_conceded ASC
        LIMIT 1
        """,
        [pid, *f.params],
    )
    row["best_bowling"] = f"{bb_row['wickets']}/{bb_row['runs_conceded']}" if bb_row else "N/A"

    return {"player": player["name"], "perspective": "bowling", "stats": row}


@player_tools.tool()
def get_player_comparison(
    player1: Annotated[str, "First player name"],
    player2: Annotated[str, "Second player name"],
    perspective: Annotated[
        Literal["batting", "bowling"],
        "Compare batting or bowling stats",
    ] = "batting",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    venue: Annotated[str | None, "Filter: venue (partial)"] = None,
    city: Annotated[str | None, "Filter: city (partial)"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict[str, Any]:
    """How do two players compare? Side-by-side career stats comparison.

    Provide two player names and get their stats next to each other for easy
    comparison. Supports all standard filters.
    """
    kwargs = dict(
        perspective=perspective,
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
    stats1 = get_player_stats(player_name=player1, **kwargs)
    stats2 = get_player_stats(player_name=player2, **kwargs)

    return {
        "comparison": {
            "player1": stats1,
            "player2": stats2,
        },
        "perspective": perspective,
    }


@player_tools.tool()
def get_season_stats(
    player_name: Annotated[str, "Player name (or partial match)"],
    perspective: Annotated[
        Literal["batting", "bowling"],
        "Batting or bowling breakdown",
    ] = "batting",
    match_type: Annotated[str | None, "Filter: Test, ODI, T20I, etc."] = None,
    gender: Annotated[str | None, "Filter: male or female"] = None,
    team: Annotated[str | None, "Filter: team"] = None,
    opposition: Annotated[str | None, "Filter: opponent team"] = None,
    venue: Annotated[str | None, "Filter: venue (partial)"] = None,
    city: Annotated[str | None, "Filter: city (partial)"] = None,
    season: Annotated[str | None, "Filter: season"] = None,
    event_name: Annotated[str | None, "Filter: tournament/series (partial)"] = None,
    date_from: Annotated[str | None, "Filter: start date (ISO 8601)"] = None,
    date_to: Annotated[str | None, "Filter: end date (ISO 8601)"] = None,
) -> dict[str, Any]:
    """How has a player performed year by year? Season-wise stats breakdown.

    Shows a table of stats grouped by calendar year, useful for tracking
    form trends, peak years, and career progression.
    """
    player = _resolve_player_id(player_name)
    if not player:
        return {"error": f"Player '{player_name}' not found"}

    pid = player["id"]
    f = build_match_filters(
        _build_filters(
            match_type,
            gender,
            team,
            opposition,
            venue,
            city,
            season,
            event_name,
            date_from,
            date_to,
        ),
    )

    if perspective == "batting":
        rows = query(
            f"""
            SELECT
                EXTRACT(YEAR FROM m.start_date)::INT AS year,
                COUNT(DISTINCT bs.match_id) AS matches,
                COUNT(*) AS innings,
                SUM(bs.runs) AS runs,
                MAX(bs.runs) AS high_score,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(COUNT(*) - SUM(CASE WHEN bs.not_out THEN 1 ELSE 0 END), 0), 2) AS average,
                ROUND(SUM(bs.runs)::DOUBLE / NULLIF(SUM(bs.balls_faced), 0) * 100, 2) AS strike_rate,
                SUM(CASE WHEN bs.runs >= 100 THEN 1 ELSE 0 END) AS hundreds,
                SUM(CASE WHEN bs.runs >= 50 AND bs.runs < 100 THEN 1 ELSE 0 END) AS fifties
            FROM batting_scorecard bs
            JOIN matches m ON m.id = bs.match_id
            WHERE bs.player_id = ? {f.and_clause}
            GROUP BY EXTRACT(YEAR FROM m.start_date)
            ORDER BY year
            """,
            [pid, *f.params],
        )
    else:
        rows = query(
            f"""
            SELECT
                EXTRACT(YEAR FROM m.start_date)::INT AS year,
                COUNT(DISTINCT bw.match_id) AS matches,
                COUNT(*) AS innings,
                ROUND(SUM(bw.overs)::DOUBLE, 1) AS overs,
                SUM(bw.wickets) AS wickets,
                SUM(bw.runs_conceded) AS runs,
                ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(bw.wickets), 0), 2) AS average,
                ROUND(SUM(bw.runs_conceded)::DOUBLE / NULLIF(SUM(FLOOR(bw.overs) * 6 + ROUND((bw.overs % 1) * 10)) / 6.0, 0), 2) AS economy,
                SUM(CASE WHEN bw.wickets >= 5 THEN 1 ELSE 0 END) AS five_wicket_hauls
            FROM bowling_scorecard bw
            JOIN matches m ON m.id = bw.match_id
            WHERE bw.player_id = ? {f.and_clause}
            GROUP BY EXTRACT(YEAR FROM m.start_date)
            ORDER BY year
            """,
            [pid, *f.params],
        )

    if not rows:
        return {"player": player["name"], "perspective": perspective, "error": "No data found"}

    return {"player": player["name"], "perspective": perspective, "seasons": rows}
