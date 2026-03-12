"""DuckDB bulk loader for Cricsheet data.

Orchestrates: download -> parse -> bulk insert -> derive series.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path  # noqa: TC003 — used at runtime
from typing import Any

import duckdb

from duckworth_mcp.db import get_db_path, init_db
from duckworth_mcp.ingest.download import download_cricsheet, download_player_registry
from duckworth_mcp.ingest.parser import parse_match, parse_player_registry

logger = logging.getLogger(__name__)

# Match format directories under data/raw/
FORMAT_DIRS = [
    "tests_male",
    "odis_male",
    "t20s_male",
    "tests_female",
    "odis_female",
    "t20s_female",
]


def _collect_match_files(data_dir: Path) -> list[Path]:
    """Collect all JSON match files from extracted directories."""
    files: list[Path] = []
    raw_dir = data_dir / "raw"
    for fmt_dir_name in FORMAT_DIRS:
        fmt_dir = raw_dir / fmt_dir_name
        if fmt_dir.is_dir():
            json_files = sorted(fmt_dir.glob("*.json"))
            files.extend(json_files)
            logger.info("  %s: %d files", fmt_dir_name, len(json_files))
    return files


def _bulk_insert(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    rows: list[dict[str, Any]],
    columns: list[str],
) -> int:
    """Insert rows into a table using parameterized batch INSERT.

    Returns the number of rows inserted.
    """
    if not rows:
        return 0

    placeholders = ", ".join(["?"] * len(columns))
    col_names = ", ".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({col_names}) VALUES ({placeholders})"

    values = [tuple(row.get(col) for col in columns) for row in rows]
    conn.executemany(sql, values)
    return len(values)


# Column orderings matching schema.sql
MATCH_COLS = [
    "id",
    "match_type",
    "gender",
    "team1",
    "team2",
    "season",
    "start_date",
    "end_date",
    "venue",
    "city",
    "venue_id",
    "event_name",
    "event_match_number",
    "event_group",
    "balls_per_over",
    "outcome_winner",
    "outcome_by_type",
    "outcome_by_amount",
    "outcome_result",
    "outcome_method",
    "toss_winner",
    "toss_decision",
    "player_of_match",
    "series_id",
]

INNINGS_COLS = [
    "id",
    "match_id",
    "innings_number",
    "batting_team",
    "bowling_team",
    "target_runs",
    "target_overs",
    "super_over",
    "declared",
    "forfeited",
    "total_runs",
    "total_wickets",
    "total_overs",
    "extras_total",
    "extras_byes",
    "extras_legbyes",
    "extras_wides",
    "extras_noballs",
    "extras_penalty",
]

DELIVERY_COLS = [
    "id",
    "innings_id",
    "match_id",
    "over_number",
    "ball_number",
    "batter",
    "bowler",
    "non_striker",
    "runs_batter",
    "runs_extras",
    "runs_total",
    "extras_type",
    "extras_runs",
    "wicket_kind",
    "wicket_player_out",
    "wicket_fielders",
    "review_by",
    "review_umpire",
    "review_batter",
    "review_decision",
    "review_type",
    "review_umpires_call",
]

BATTING_SC_COLS = [
    "id",
    "innings_id",
    "match_id",
    "player_id",
    "batting_position",
    "runs",
    "balls_faced",
    "fours",
    "sixes",
    "strike_rate",
    "not_out",
    "dismissal_kind",
    "dismissal_bowler",
    "dismissal_fielder",
    "dismissal_text",
]

BOWLING_SC_COLS = [
    "id",
    "innings_id",
    "match_id",
    "player_id",
    "overs",
    "maidens",
    "runs_conceded",
    "wickets",
    "economy",
    "wides",
    "noballs",
    "dot_balls",
]

PARTNERSHIP_COLS = [
    "id",
    "innings_id",
    "match_id",
    "wicket_number",
    "batter1_id",
    "batter2_id",
    "runs",
    "balls",
    "is_unbroken",
]

FOW_COLS = [
    "id",
    "innings_id",
    "match_id",
    "wicket_number",
    "player_out_id",
    "runs_at_fall",
    "overs_at_fall",
    "partnership_runs",
]

MILESTONE_COLS = [
    "id",
    "match_id",
    "innings_id",
    "player_id",
    "milestone_type",
    "value",
    "career_count",
]

DRS_COLS = [
    "id",
    "match_id",
    "innings_id",
    "over_number",
    "reviewing_team",
    "batter_id",
    "bowler_id",
    "umpire",
    "original_decision",
    "review_result",
    "review_type",
]

PLAYING_XI_COLS = [
    "match_id",
    "team",
    "player_id",
    "is_captain",
    "is_keeper",
    "batting_position",
]

PLAYER_COLS = ["id", "name", "batting_hand", "bowling_style", "playing_role", "country"]


def _parse_and_accumulate(
    match_files: list[Path],
) -> dict[str, list[dict[str, Any]]]:
    """Parse all match files and accumulate rows by table."""
    accum: dict[str, list[dict[str, Any]]] = {
        "matches": [],
        "innings": [],
        "deliveries": [],
        "batting_scorecard": [],
        "bowling_scorecard": [],
        "partnerships": [],
        "fall_of_wickets": [],
        "milestones": [],
        "drs_reviews": [],
        "playing_xi": [],
    }

    parsed = 0
    failed = 0
    for filepath in match_files:
        result = parse_match(filepath)
        if result is None:
            failed += 1
            continue

        accum["matches"].append(result["match"])
        accum["innings"].extend(result["innings"])
        accum["deliveries"].extend(result["deliveries"])
        accum["batting_scorecard"].extend(result["batting_scorecard"])
        accum["bowling_scorecard"].extend(result["bowling_scorecard"])
        accum["partnerships"].extend(result["partnerships"])
        accum["fall_of_wickets"].extend(result["fall_of_wickets"])
        accum["milestones"].extend(result["milestones"])
        accum["drs_reviews"].extend(result["drs_reviews"])
        accum["playing_xi"].extend(result["playing_xi"])

        parsed += 1
        if parsed % 500 == 0:
            logger.info("  Parsed %d / %d matches ...", parsed, len(match_files))

    logger.info("Parsing complete: %d succeeded, %d failed", parsed, failed)
    return accum


def _load_tables(
    conn: duckdb.DuckDBPyConnection,
    accum: dict[str, list[dict[str, Any]]],
) -> None:
    """Bulk-insert all parsed data into DuckDB tables."""
    table_map: list[tuple[str, list[str]]] = [
        ("matches", MATCH_COLS),
        ("innings", INNINGS_COLS),
        ("deliveries", DELIVERY_COLS),
        ("batting_scorecard", BATTING_SC_COLS),
        ("bowling_scorecard", BOWLING_SC_COLS),
        ("partnerships", PARTNERSHIP_COLS),
        ("fall_of_wickets", FOW_COLS),
        ("milestones", MILESTONE_COLS),
        ("drs_reviews", DRS_COLS),
        ("playing_xi", PLAYING_XI_COLS),
    ]

    for table_name, columns in table_map:
        rows = accum.get(table_name, [])
        count = _bulk_insert(conn, table_name, rows, columns)
        logger.info("  %-25s %8d rows", table_name, count)


def _derive_series(conn: duckdb.DuckDBPyConnection) -> int:
    """Derive the series table from match data and update matches.series_id.

    Groups matches by (event_name, season, match_type) and computes aggregates.
    Returns number of series created.
    """
    conn.execute("DELETE FROM series")

    conn.execute("""
        INSERT INTO series (
            id, event_name, season, match_type,
            team1, team2, start_date, end_date,
            total_matches, total_runs, total_wickets,
            winner, score_line, significance
        )
        SELECT
            event_name || '|' || COALESCE(season, '') || '|' || COALESCE(match_type, '')
                AS id,
            event_name,
            season,
            match_type,
            -- For bilateral series, pick the two teams
            MIN(team1) AS team1,
            MAX(team2) AS team2,
            MIN(start_date) AS start_date,
            MAX(end_date) AS end_date,
            COUNT(*) AS total_matches,
            -- Aggregate runs/wickets from innings
            COALESCE((
                SELECT SUM(i.total_runs) FROM innings i
                WHERE i.match_id IN (
                    SELECT m2.id FROM matches m2
                    WHERE m2.event_name = matches.event_name
                      AND COALESCE(m2.season, '') = COALESCE(matches.season, '')
                      AND COALESCE(m2.match_type, '') = COALESCE(matches.match_type, '')
                )
            ), 0) AS total_runs,
            COALESCE((
                SELECT SUM(i.total_wickets) FROM innings i
                WHERE i.match_id IN (
                    SELECT m2.id FROM matches m2
                    WHERE m2.event_name = matches.event_name
                      AND COALESCE(m2.season, '') = COALESCE(matches.season, '')
                      AND COALESCE(m2.match_type, '') = COALESCE(matches.match_type, '')
                )
            ), 0) AS total_wickets,
            -- Series winner = team with most wins
            (
                SELECT outcome_winner FROM matches m3
                WHERE m3.event_name = matches.event_name
                  AND COALESCE(m3.season, '') = COALESCE(matches.season, '')
                  AND COALESCE(m3.match_type, '') = COALESCE(matches.match_type, '')
                  AND m3.outcome_winner IS NOT NULL
                GROUP BY outcome_winner
                ORDER BY COUNT(*) DESC
                LIMIT 1
            ) AS winner,
            NULL AS score_line,
            3 AS significance
        FROM matches
        WHERE event_name IS NOT NULL
        GROUP BY event_name, season, match_type
    """)

    # Update matches.series_id
    conn.execute("""
        UPDATE matches
        SET series_id = event_name || '|' || COALESCE(season, '') || '|' || COALESCE(match_type, '')
        WHERE event_name IS NOT NULL
    """)

    # Compute score_line for bilateral series (2 distinct teams)
    conn.execute("""
        UPDATE series
        SET score_line = (
            SELECT
                CAST(SUM(CASE WHEN m.outcome_winner = series.team1 THEN 1 ELSE 0 END) AS VARCHAR)
                || '-'
                || CAST(SUM(CASE WHEN m.outcome_winner = series.team2 THEN 1 ELSE 0 END) AS VARCHAR)
            FROM matches m
            WHERE m.series_id = series.id
        )
        WHERE (
            SELECT COUNT(DISTINCT t) FROM (
                SELECT team1 AS t FROM matches WHERE series_id = series.id
                UNION
                SELECT team2 AS t FROM matches WHERE series_id = series.id
            )
        ) = 2
    """)

    count = conn.execute("SELECT COUNT(*) FROM series").fetchone()[0]
    logger.info("  Derived %d series", count)
    return count


def _resolve_venues(conn: duckdb.DuckDBPyConnection) -> int:
    """Populate venues table from distinct (venue, city) and link matches."""
    conn.execute("DELETE FROM venues")
    conn.execute("""
        INSERT INTO venues (id, name, city, country)
        SELECT
            ROW_NUMBER() OVER (ORDER BY venue, city) AS id,
            venue AS name,
            city,
            NULL AS country
        FROM (
            SELECT DISTINCT venue, city
            FROM matches
            WHERE venue IS NOT NULL
        )
    """)
    conn.execute("""
        UPDATE matches
        SET venue_id = (
            SELECT v.id FROM venues v
            WHERE v.name = matches.venue
              AND (v.city = matches.city OR (v.city IS NULL AND matches.city IS NULL))
        )
        WHERE venue IS NOT NULL
    """)
    count = conn.execute("SELECT COUNT(*) FROM venues").fetchone()[0]
    logger.info("  Resolved %d venues", count)
    return count


def run_ingest(db_path: str | None = None) -> None:
    """Full pipeline: download -> parse all -> bulk insert into DuckDB -> derive series.

    Args:
        db_path: Override DB path. Uses DUCKWORTH_MCP_DB env var or default if None.
    """
    import os

    if db_path:
        os.environ["DUCKWORTH_MCP_DB"] = db_path

    t0 = time.monotonic()
    data_dir = get_db_path().parent
    logger.info("=== Cricket MCP Ingest: Full Pipeline ===")
    logger.info("Data directory: %s", data_dir)

    # Step 1: Download
    logger.info("--- Step 1: Download Cricsheet data ---")
    download_cricsheet(data_dir)
    csv_path = download_player_registry(data_dir)

    # Step 2: Parse player registry
    logger.info("--- Step 2: Parse player registry ---")
    players = parse_player_registry(csv_path)

    # Step 3: Collect and parse match files
    logger.info("--- Step 3: Parse match files ---")
    match_files = _collect_match_files(data_dir)
    logger.info("Found %d match files to parse", len(match_files))
    accum = _parse_and_accumulate(match_files)

    # Step 4: Initialize DB and bulk load
    logger.info("--- Step 4: Bulk load into DuckDB ---")
    init_db()
    conn = duckdb.connect(str(get_db_path()), read_only=False)
    try:
        # Load players first (referenced by foreign keys)
        player_count = _bulk_insert(conn, "players", players, PLAYER_COLS)
        logger.info("  %-25s %8d rows", "players", player_count)

        _load_tables(conn, accum)

        # Step 5: Derive series and resolve venues
        logger.info("--- Step 5: Derive series & venues ---")
        _resolve_venues(conn)
        _derive_series(conn)
    finally:
        conn.close()

    elapsed = time.monotonic() - t0
    logger.info("=== Ingest complete in %.1f seconds ===", elapsed)
    logger.info(
        "  Matches: %d | Innings: %d | Deliveries: %d | Players: %d",
        len(accum["matches"]),
        len(accum["innings"]),
        len(accum["deliveries"]),
        len(players),
    )


def run_update(db_path: str | None = None) -> None:
    """Incremental update: re-download, only insert new matches.

    Args:
        db_path: Override DB path. Uses DUCKWORTH_MCP_DB env var or default if None.
    """
    import os

    if db_path:
        os.environ["DUCKWORTH_MCP_DB"] = db_path

    t0 = time.monotonic()
    data_dir = get_db_path().parent
    logger.info("=== Cricket MCP Ingest: Incremental Update ===")

    # Step 1: Re-download (If-Modified-Since will skip unchanged files)
    logger.info("--- Step 1: Check for updates ---")
    download_cricsheet(data_dir)
    csv_path = download_player_registry(data_dir)

    # Step 2: Find new matches
    logger.info("--- Step 2: Identify new matches ---")
    init_db()
    conn = duckdb.connect(str(get_db_path()), read_only=False)
    try:
        existing_ids: set[str] = set()
        result = conn.execute("SELECT id FROM matches").fetchall()
        existing_ids = {row[0] for row in result}
        logger.info("  Existing matches in DB: %d", len(existing_ids))

        match_files = _collect_match_files(data_dir)
        new_files = [f for f in match_files if f.stem not in existing_ids]
        logger.info("  New match files to parse: %d", len(new_files))

        if not new_files:
            logger.info("No new matches found. Database is up to date.")
            return

        # Step 3: Parse new matches
        logger.info("--- Step 3: Parse new matches ---")
        accum = _parse_and_accumulate(new_files)

        # Step 4: Load new players from registry (safe to re-insert with OR REPLACE)
        logger.info("--- Step 4: Load new data ---")
        players = parse_player_registry(csv_path)
        player_count = _bulk_insert(conn, "players", players, PLAYER_COLS)
        logger.info("  %-25s %8d rows (upserted)", "players", player_count)

        _load_tables(conn, accum)

        # Step 5: Re-derive series (includes new matches)
        logger.info("--- Step 5: Re-derive series & venues ---")
        _resolve_venues(conn)
        _derive_series(conn)
    finally:
        conn.close()

    elapsed = time.monotonic() - t0
    logger.info("=== Update complete in %.1f seconds ===", elapsed)
    logger.info("  New matches loaded: %d", len(accum["matches"]))
