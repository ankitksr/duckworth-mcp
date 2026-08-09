"""DuckDB bulk loader for Cricsheet data.

Orchestrates: download -> parse -> bulk insert -> derive series.
"""

from __future__ import annotations

import csv
import logging
import multiprocessing
import os
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path  # noqa: TC003 — used at runtime
from typing import Any

import duckdb

from duckworth_mcp.db import create_indexes, get_db_path, init_db
from duckworth_mcp.ingest.download import (
    DATA_SOURCES,
    download_cricsheet,
    download_player_meta,
    download_player_registry,
)
from duckworth_mcp.ingest.parser import parse_match, parse_player_registry

logger = logging.getLogger(__name__)

# Derived from the single-source-of-truth registry in download.py.
# To add a league, edit DATA_SOURCES there — this list updates automatically.
FORMAT_DIRS = [src.dir_name for src in DATA_SOURCES]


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


_NULL_SENTINEL = "\\N"

# Primary-key columns per table (for dedup during bulk load).
# Tables not listed here have no PK dedup applied.
_PK_COLS: dict[str, list[str]] = {
    "players": ["id"],
    "matches": ["id"],
    "innings": ["id"],
    "deliveries": ["innings_id", "id"],
    "batting_scorecard": ["id"],
    "bowling_scorecard": ["id"],
    "partnerships": ["id"],
    "fall_of_wickets": ["id"],
    "milestones": ["id"],
    "drs_reviews": ["id"],
    "playing_xi": ["match_id", "player_id"],
    "match_officials": ["match_id", "name", "role"],
}

# Foreign-key relationships per table: column → referenced table.
# Used to filter orphan rows before inserting into the real table.
_FK_REFS: dict[str, dict[str, str]] = {
    "innings": {"match_id": "matches"},
    "deliveries": {
        "innings_id": "innings",
        "match_id": "matches",
        "batter_id": "players",
        "bowler_id": "players",
        "non_striker_id": "players",
        "wicket_player_out_id": "players",
    },
    "batting_scorecard": {"innings_id": "innings", "match_id": "matches", "player_id": "players"},
    "bowling_scorecard": {"innings_id": "innings", "match_id": "matches", "player_id": "players"},
    "partnerships": {
        "innings_id": "innings",
        "match_id": "matches",
        "batter1_id": "players",
        "batter2_id": "players",
    },
    "fall_of_wickets": {"innings_id": "innings", "match_id": "matches", "player_out_id": "players"},
    "milestones": {"innings_id": "innings", "match_id": "matches", "player_id": "players"},
    "drs_reviews": {
        "innings_id": "innings",
        "match_id": "matches",
        "batter_id": "players",
        "bowler_id": "players",
    },
    "playing_xi": {"match_id": "matches", "player_id": "players"},
    "match_officials": {"match_id": "matches"},
}


def _write_csv(rows: list[dict[str, Any]], columns: list[str]) -> str:
    """Write rows to a temp CSV and return the file path.

    Uses \\N as the NULL sentinel (Postgres convention) so that genuine empty
    strings are preserved. Booleans are lowercased for DuckDB compatibility.
    """
    fd, path = tempfile.mkstemp(suffix=".csv")
    with os.fdopen(fd, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            csv_row: list[Any] = []
            for col in columns:
                val = row.get(col)
                if val is None:
                    csv_row.append(_NULL_SENTINEL)
                elif isinstance(val, bool):
                    csv_row.append("true" if val else "false")
                else:
                    csv_row.append(val)
            writer.writerow(csv_row)
    return path


def _bulk_insert(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    *,
    upsert: bool = False,
) -> int:
    """Insert rows into a DuckDB table via COPY FROM temp CSV.

    Strategy for fresh ingest (fast path):
      1. COPY CSV into a temporary staging table (no constraints).
      2. Deduplicate on PK columns (keep first occurrence).
      3. Filter out rows with FK references to missing parent rows.
      4. INSERT INTO the real table SELECT FROM staging.

    For incremental updates, set upsert=True to fall back to batched INSERT
    with ON CONFLICT DO UPDATE (only works on tables with a PRIMARY KEY).

    Returns the number of rows inserted.
    """
    if not rows:
        return 0

    col_names = ", ".join(columns)

    # Upsert path: small incremental batches — use executemany
    if upsert:
        placeholders = ", ".join(["?"] * len(columns))
        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
        sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders}) ON CONFLICT DO UPDATE SET {set_clause}"
        values = [tuple(row.get(col) for col in columns) for row in rows]
        conn.executemany(sql, values)
        return len(values)

    # Fast path: CSV → staging table → dedup + FK filter → real table
    staging = f"_stg_{table}"
    csv_path = _write_csv(rows, columns)
    try:
        # 1. Clone target table structure (inherits column types, no constraints)
        conn.execute(f"DROP TABLE IF EXISTS {staging}")
        conn.execute(f"CREATE TEMP TABLE {staging} AS SELECT * FROM {table} LIMIT 0")
        conn.execute(f"COPY {staging} ({col_names}) FROM '{csv_path}' (FORMAT CSV, HEADER, NULL '{_NULL_SENTINEL}')")
    finally:
        os.unlink(csv_path)

    # 2. Build SELECT with dedup and FK filtering
    pk_cols = _PK_COLS.get(table)
    fk_refs = _FK_REFS.get(table, {})

    select = f"SELECT {col_names} FROM {staging} s"
    where_clauses: list[str] = []

    # FK existence checks (skip nullable FK columns like player_out_id)
    for fk_col, parent_table in fk_refs.items():
        where_clauses.append(f"(s.{fk_col} IS NULL OR s.{fk_col} IN (SELECT id FROM {parent_table}))")

    if where_clauses:
        select += " WHERE " + " AND ".join(where_clauses)

    # Dedup: keep first row per PK
    if pk_cols:
        pk_list = ", ".join(f"s.{c}" for c in pk_cols)
        select += f" QUALIFY ROW_NUMBER() OVER (PARTITION BY {pk_list} ORDER BY (SELECT NULL)) = 1"

    inserted = conn.execute(f"INSERT INTO {table} ({col_names}) {select}").fetchone()
    count = inserted[0] if inserted else 0

    skipped = len(rows) - count
    if skipped > 0:
        logger.warning("    %s: skipped %d rows (duplicate PKs or missing FK refs)", table, skipped)

    conn.execute(f"DROP TABLE IF EXISTS {staging}")
    return count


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
    "player_of_match_id",
    "event_stage",
    "ingested_at",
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
    "batter_id",
    "bowler",
    "bowler_id",
    "non_striker",
    "non_striker_id",
    "runs_batter",
    "runs_extras",
    "runs_total",
    "extras_type",
    "extras_runs",
    "wicket_kind",
    "wicket_player_out",
    "wicket_player_out_id",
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
    "dismissal_bowler_id",
    "dismissal_fielders",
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

PLAYER_COLS = [
    "id",
    "name",
    "batting_hand",
    "bowling_style",
    "playing_role",
    "country",
    "cricinfo_id",
    "cricbuzz_id",
    "unique_name",
    "bowling_style_broad",
    "bowling_style_arm",
]

OFFICIALS_COLS = ["match_id", "name", "role"]


_TABLE_KEYS = [
    "matches",
    "innings",
    "deliveries",
    "batting_scorecard",
    "bowling_scorecard",
    "partnerships",
    "fall_of_wickets",
    "milestones",
    "drs_reviews",
    "playing_xi",
    "match_officials",
]


def _merge_result(accum: dict[str, list], result: dict[str, Any]) -> None:
    """Merge a single parse result into the accumulator."""
    accum["matches"].append(result["match"])
    for key in _TABLE_KEYS[1:]:
        accum[key].extend(result[key])


def _parse_and_accumulate(
    match_files: list[Path],
) -> dict[str, list[dict[str, Any]]]:
    """Parse all match files in parallel and accumulate rows by table.

    Uses ProcessPoolExecutor to saturate CPU cores during the parse-heavy step.
    Falls back to serial parsing if the file count is small.
    """
    accum: dict[str, list[dict[str, Any]]] = {k: [] for k in _TABLE_KEYS}

    total = len(match_files)
    if total == 0:
        return accum

    # For small batches, skip multiprocessing overhead
    workers = min(os.cpu_count() or 4, max(1, total // 100))
    if workers <= 1 or total < 200:
        return _parse_serial(match_files, accum)

    logger.info("  Parsing %d files with %d workers ...", total, workers)

    parsed = 0
    failed = 0

    # Use imap_unordered via ProcessPoolExecutor for best throughput.
    # Chunk files so each worker gets a meaningful batch, reducing IPC overhead.
    chunk_size = max(50, total // (workers * 4))
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=multiprocessing.get_context("fork"),
    ) as pool:
        for result in pool.map(parse_match, match_files, chunksize=chunk_size):
            if result is None:
                failed += 1
                continue
            _merge_result(accum, result)
            parsed += 1
            if parsed % 2000 == 0:
                logger.info("  Parsed %d / %d matches ...", parsed, total)

    logger.info("Parsing complete: %d succeeded, %d failed", parsed, failed)
    return accum


def _parse_serial(
    match_files: list[Path],
    accum: dict[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """Serial fallback for small file counts."""
    total = len(match_files)
    parsed = 0
    failed = 0
    for filepath in match_files:
        result = parse_match(filepath)
        if result is None:
            failed += 1
            continue
        _merge_result(accum, result)
        parsed += 1
        if parsed % 500 == 0:
            logger.info("  Parsed %d / %d matches ...", parsed, total)

    logger.info("Parsing complete: %d succeeded, %d failed", parsed, failed)
    return accum


def _insert_table(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    upsert: bool = False,
) -> int:
    """Insert a single table with timing and logging."""
    t0 = time.monotonic()
    count = _bulk_insert(conn, table_name, rows, columns, upsert=upsert)
    elapsed = time.monotonic() - t0
    logger.info("  %-25s %8d rows  (%.1fs)", table_name, count, elapsed)
    return count


def _load_tables(
    conn: duckdb.DuckDBPyConnection,
    accum: dict[str, list[dict[str, Any]]],
) -> None:
    """Bulk-insert all parsed data into DuckDB tables.

    Load order matters because of FK constraints — DuckDB blocks UPDATE on
    parent rows that are already referenced by children.  We therefore:
      1. Load matches (parent)
      2. Resolve venues + set series_id  (UPDATEs matches — no children yet)
      3. Load innings (needed by series derivation for run/wicket aggregates)
      4. Derive series table (INSERT only — matches.series_id already set)
      5. Load all remaining child tables
    """
    # --- Phase 1: matches (parent, no children yet) ---
    _insert_table(conn, "matches", MATCH_COLS, accum.get("matches", []))

    # --- Phase 2: resolve venues & series_id on matches ---
    logger.info("  Resolving venues & series_id ...")
    _resolve_venues(conn)
    _set_series_id(conn)

    # --- Phase 3: innings (needed by _derive_series for aggregates) ---
    _insert_table(conn, "innings", INNINGS_COLS, accum.get("innings", []))

    # --- Phase 4: derive series table ---
    _derive_series(conn)

    # --- Phase 5: remaining child tables ---
    child_tables: list[tuple[str, list[str]]] = [
        ("deliveries", DELIVERY_COLS),
        ("batting_scorecard", BATTING_SC_COLS),
        ("bowling_scorecard", BOWLING_SC_COLS),
        ("partnerships", PARTNERSHIP_COLS),
        ("fall_of_wickets", FOW_COLS),
        ("milestones", MILESTONE_COLS),
        ("drs_reviews", DRS_COLS),
        ("playing_xi", PLAYING_XI_COLS),
        ("match_officials", OFFICIALS_COLS),
    ]
    for table_name, columns in child_tables:
        _insert_table(conn, table_name, columns, accum.get(table_name, []))

    # --- Phase 6: derive player countries from international match appearances ---
    _derive_player_countries(conn)

    # --- Phase 7: derive venue countries from home-team heuristic ---
    _enrich_venue_countries(conn)


def _set_series_id(conn: duckdb.DuckDBPyConnection) -> None:
    """Set matches.series_id before any child tables are loaded.

    Must run while matches has no FK children, since DuckDB blocks UPDATE
    on parent rows that are referenced by children.
    """
    conn.execute("""
        UPDATE matches
        SET series_id = event_name || '|' || COALESCE(season, '') || '|' || COALESCE(match_type, '')
        WHERE event_name IS NOT NULL
          AND series_id IS NULL
    """)
    linked = conn.execute("SELECT COUNT(*) FROM matches WHERE series_id IS NOT NULL").fetchone()[0]
    logger.info("  Linked %d matches to series", linked)


def _derive_series(conn: duckdb.DuckDBPyConnection) -> int:
    """Derive the series table from match + innings data.

    Expects matches.series_id to already be set (by _set_series_id).
    Groups matches by (event_name, season, match_type). Classifies each group
    as 'bilateral' (exactly 2 teams) or 'tournament' (3+ teams) and populates
    fields accordingly:
      - bilateral: team1, team2, score_line, winner = series winner
      - tournament: team1/team2/score_line = NULL, winner = final winner
    """
    # Delete existing series rows so they can be re-derived from scratch.
    # matches.series_id is a plain VARCHAR (no FK to series), so this is safe.
    # We intentionally keep matches.series_id intact — the bilateral/tournament
    # UPDATE queries below depend on it.
    conn.execute("DELETE FROM series")

    # Step 1: Insert base series with team count and run/wicket aggregates
    conn.execute("""
        INSERT INTO series (
            id, event_name, season, match_type, series_type,
            team1, team2, start_date, end_date,
            num_teams, total_matches, total_runs, total_wickets,
            winner, score_line, significance
        )
        WITH grouped AS (
            SELECT
                event_name || '|' || COALESCE(season, '') || '|' || COALESCE(match_type, '')
                    AS id,
                event_name,
                season,
                match_type,
                MIN(start_date) AS start_date,
                MAX(COALESCE(end_date, start_date)) AS end_date,
                COUNT(*) AS total_matches,
            FROM matches
            WHERE event_name IS NOT NULL
            GROUP BY event_name, season, match_type
        ),
        team_counts AS (
            SELECT
                g.id,
                (SELECT COUNT(DISTINCT t) FROM (
                    SELECT team1 AS t FROM matches m
                    WHERE m.event_name = g.event_name
                      AND COALESCE(m.season, '') = COALESCE(g.season, '')
                      AND COALESCE(m.match_type, '') = COALESCE(g.match_type, '')
                    UNION
                    SELECT team2 FROM matches m
                    WHERE m.event_name = g.event_name
                      AND COALESCE(m.season, '') = COALESCE(g.season, '')
                      AND COALESCE(m.match_type, '') = COALESCE(g.match_type, '')
                )) AS num_teams
            FROM grouped g
        ),
        runs_wickets AS (
            SELECT
                g.id,
                COALESCE(SUM(i.total_runs), 0) AS total_runs,
                COALESCE(SUM(i.total_wickets), 0) AS total_wickets
            FROM grouped g
            JOIN matches m ON m.event_name = g.event_name
                AND COALESCE(m.season, '') = COALESCE(g.season, '')
                AND COALESCE(m.match_type, '') = COALESCE(g.match_type, '')
            JOIN innings i ON i.match_id = m.id
            GROUP BY g.id
        )
        SELECT
            g.id,
            g.event_name,
            g.season,
            g.match_type,
            CASE WHEN tc.num_teams <= 2 THEN 'bilateral' ELSE 'tournament' END AS series_type,
            NULL AS team1,
            NULL AS team2,
            g.start_date,
            g.end_date,
            tc.num_teams,
            g.total_matches,
            COALESCE(rw.total_runs, 0),
            COALESCE(rw.total_wickets, 0),
            NULL AS winner,
            NULL AS score_line,
            3 AS significance
        FROM grouped g
        JOIN team_counts tc ON tc.id = g.id
        LEFT JOIN runs_wickets rw ON rw.id = g.id
    """)

    # Step 2: Populate bilateral series fields (team1, team2, score_line, winner)
    conn.execute("""
        UPDATE series
        SET
            team1 = (SELECT MIN(t) FROM (
                SELECT team1 AS t FROM matches WHERE series_id = series.id
                UNION SELECT team2 FROM matches WHERE series_id = series.id
            )),
            team2 = (SELECT MAX(t) FROM (
                SELECT team1 AS t FROM matches WHERE series_id = series.id
                UNION SELECT team2 FROM matches WHERE series_id = series.id
            ))
        WHERE series_type = 'bilateral'
    """)

    conn.execute("""
        UPDATE series
        SET
            score_line = (
                SELECT
                    CAST(SUM(CASE WHEN m.outcome_winner = series.team1 THEN 1 ELSE 0 END) AS VARCHAR)
                    || '-'
                    || CAST(SUM(CASE WHEN m.outcome_winner = series.team2 THEN 1 ELSE 0 END) AS VARCHAR)
                    || '-'
                    || CAST(SUM(CASE WHEN m.outcome_winner IS NULL THEN 1 ELSE 0 END) AS VARCHAR)
                FROM matches m WHERE m.series_id = series.id
            ),
            winner = (
                SELECT outcome_winner FROM matches m
                WHERE m.series_id = series.id AND m.outcome_winner IS NOT NULL
                GROUP BY outcome_winner ORDER BY COUNT(*) DESC, outcome_winner ASC LIMIT 1
            )
        WHERE series_type = 'bilateral'
    """)

    # Step 3: Populate tournament winner (winner of the last match / final)
    conn.execute("""
        UPDATE series
        SET winner = (
            SELECT m.outcome_winner
            FROM matches m
            WHERE m.series_id = series.id
              AND m.outcome_winner IS NOT NULL
            ORDER BY m.start_date DESC, m.event_match_number DESC
            LIMIT 1
        )
        WHERE series_type = 'tournament'
    """)

    bilateral = conn.execute("SELECT COUNT(*) FROM series WHERE series_type = 'bilateral'").fetchone()[0]
    tournament = conn.execute("SELECT COUNT(*) FROM series WHERE series_type = 'tournament'").fetchone()[0]
    logger.info("  Derived %d series (%d bilateral, %d tournaments)", bilateral + tournament, bilateral, tournament)
    return bilateral + tournament


def _resolve_venues(conn: duckdb.DuckDBPyConnection) -> int:
    """Populate venues table from distinct (venue, city) and link matches.

    Incremental-safe: inserts only new (venue, city) pairs and assigns
    IDs starting after the current max.
    """
    max_id = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM venues"
    ).fetchone()[0]
    conn.execute(f"""
        INSERT INTO venues (id, name, city, country)
        SELECT
            {max_id} + ROW_NUMBER() OVER (ORDER BY venue, city) AS id,
            venue AS name,
            city,
            NULL AS country
        FROM (
            SELECT DISTINCT m.venue, m.city
            FROM matches m
            WHERE m.venue IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM venues v
                  WHERE v.name = m.venue
                    AND (v.city = m.city
                         OR (v.city IS NULL AND m.city IS NULL))
              )
        )
    """)
    conn.execute("""
        UPDATE matches
        SET venue_id = (
            SELECT v.id FROM venues v
            WHERE v.name = matches.venue
              AND (v.city = matches.city
                   OR (v.city IS NULL AND matches.city IS NULL))
        )
        WHERE venue IS NOT NULL AND venue_id IS NULL
    """)
    count = conn.execute("SELECT COUNT(*) FROM venues").fetchone()[0]
    logger.info("  Resolved %d venues", count)
    return count


def _enrich_venue_countries(conn: duckdb.DuckDBPyConnection) -> int:
    """Derive venue countries from the most frequent team at each venue in international matches.

    For international formats (Test, ODI, T20I), the team that appears most
    often at a venue is almost always the home country. Uses this heuristic
    to populate venues.country for all venues that have international matches.
    """
    result = conn.execute("""
        UPDATE venues
        SET country = derived.country
        FROM (
            WITH venue_teams AS (
                SELECT v.id, m.team1 AS team, COUNT(*) AS cnt
                FROM venues v
                JOIN matches m ON m.venue_id = v.id
                WHERE m.match_type IN ('Test', 'ODI', 'T20I')
                GROUP BY v.id, m.team1
                UNION ALL
                SELECT v.id, m.team2 AS team, COUNT(*) AS cnt
                FROM venues v
                JOIN matches m ON m.venue_id = v.id
                WHERE m.match_type IN ('Test', 'ODI', 'T20I')
                GROUP BY v.id, m.team2
            )
            SELECT id, team AS country
            FROM (
                SELECT id, team, SUM(cnt) AS total,
                       ROW_NUMBER() OVER (PARTITION BY id ORDER BY SUM(cnt) DESC) AS rn
                FROM venue_teams
                GROUP BY id, team
            )
            WHERE rn = 1
        ) derived
        WHERE venues.id = derived.id
          AND venues.country IS NULL
    """).fetchone()
    count = result[0] if result else 0

    # Strategy 2: Domestic leagues — map event_name to host country
    league_countries = {
        "Indian Premier League": "India",
        "IPL": "India",
        "Big Bash League": "Australia",
        "BBL": "Australia",
        "Pakistan Super League": "Pakistan",
        "PSL": "Pakistan",
        "Caribbean Premier League": "West Indies",
        "CPL": "West Indies",
        "The Hundred": "England",
        "SA20": "South Africa",
        "Lanka Premier League": "Sri Lanka",
        "LPL": "Sri Lanka",
        "Bangladesh Premier League": "Bangladesh",
        "BPL": "Bangladesh",
        "Major League Cricket": "United States",
        "MLC": "United States",
        "T20 Blast": "England",
        "Vitality Blast": "England",
        "County Championship": "England",
        "Sheffield Shield": "Australia",
        "Ranji Trophy": "India",
        "Super Smash": "New Zealand",
        "ILT20": "United Arab Emirates",
        "Abu Dhabi T10": "United Arab Emirates",
        "Mzansi Super League": "South Africa",
        "Afghanistan Premier League": "Afghanistan",
    }
    for league, country in league_countries.items():
        res = conn.execute(
            """
            UPDATE venues
            SET country = ?
            WHERE country IS NULL
              AND id IN (
                  SELECT DISTINCT v.id
                  FROM venues v
                  JOIN matches m ON m.venue_id = v.id
                  WHERE m.event_name ILIKE ?
              )
        """,
            [country, f"%{league}%"],
        ).fetchone()
        if res and res[0] > 0:
            count += res[0]

    filled = conn.execute("SELECT COUNT(*) FROM venues WHERE country IS NOT NULL").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM venues").fetchone()[0]
    logger.info("  Derived country for %d venues (%d / %d now populated)", count, filled, total)
    return count


def _derive_player_countries(conn: duckdb.DuckDBPyConnection) -> int:
    """Derive player countries from match appearances across multiple strategies.

    Strategy 1: International formats (Test, ODI, T20I, ODM, MDM) — the team
    a player represents IS their country.

    Strategy 2: IT20 / T20 matches where team names are actual countries (not
    franchise names like "Mumbai Indians"). Uses the set of country names
    already resolved in Strategy 1 to filter.

    For players appearing for multiple teams, the most frequent team is used.
    """
    # Strategy 1: Core international formats — team name IS the country
    result = conn.execute("""
        UPDATE players
        SET country = derived.team
        FROM (
            SELECT
                xi.player_id,
                xi.team,
                ROW_NUMBER() OVER (
                    PARTITION BY xi.player_id ORDER BY COUNT(*) DESC
                ) AS rn
            FROM playing_xi xi
            JOIN matches m ON m.id = xi.match_id
            WHERE m.match_type IN ('Test', 'ODI', 'T20I', 'ODM', 'MDM')
            GROUP BY xi.player_id, xi.team
        ) derived
        WHERE players.id = derived.player_id
          AND derived.rn = 1
          AND players.country IS NULL
    """).fetchone()
    intl_count = result[0] if result else 0
    logger.info("  Strategy 1 (international formats): set country for %d players", intl_count)

    # Strategy 2: IT20 / T20 matches where team names are real countries
    # (associate nations, women's internationals, etc. — NOT franchise leagues)
    # We match IT20/T20 team names against countries already known from Strategy 1.
    result = conn.execute("""
        UPDATE players
        SET country = derived.team
        FROM (
            SELECT
                xi.player_id,
                xi.team,
                ROW_NUMBER() OVER (
                    PARTITION BY xi.player_id ORDER BY COUNT(*) DESC
                ) AS rn
            FROM playing_xi xi
            JOIN matches m ON m.id = xi.match_id
            WHERE m.match_type IN ('IT20', 'T20')
              AND xi.team IN (SELECT DISTINCT country FROM players WHERE country IS NOT NULL)
            GROUP BY xi.player_id, xi.team
        ) derived
        WHERE players.id = derived.player_id
          AND derived.rn = 1
          AND players.country IS NULL
    """).fetchone()
    it20_count = result[0] if result else 0
    logger.info("  Strategy 2 (IT20/T20 with country-named teams): set country for %d players", it20_count)

    count = conn.execute("SELECT COUNT(*) FROM players WHERE country IS NOT NULL").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
    logger.info(
        "  Player country coverage: %d / %d (%.1f%%)",
        count,
        total,
        100.0 * count / total if total else 0,
    )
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

    # Step 4: Initialize DB (fresh) and bulk load
    logger.info("--- Step 4: Bulk load into DuckDB ---")
    db_file = get_db_path()
    if db_file.exists():
        db_file.unlink()
        logger.info("  Removed existing DB for clean ingest")
    init_db()
    conn = duckdb.connect(str(db_file), read_only=False)
    try:
        # Load players first (referenced by foreign keys)
        player_count = _bulk_insert(conn, "players", players, PLAYER_COLS)
        logger.info("  %-25s %8d rows", "players", player_count)

        # _load_tables handles the full ordering:
        #   matches → resolve venues/series_id → innings → derive series → child tables
        _load_tables(conn, accum)

        # Step 5: Create indexes (after all data is loaded for speed)
        logger.info("--- Step 5: Create indexes ---")
        create_indexes(conn)
        logger.info("  Indexes created")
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

        # Step 4: Load new players from registry.
        # Only INSERT players not already in the DB — upserting existing
        # players triggers DuckDB's DELETE+INSERT path which violates FK
        # constraints from child tables (deliveries, batting_scorecard, etc.).
        logger.info("--- Step 4: Load new data ---")
        players = parse_player_registry(csv_path)
        existing_ids = {
            row[0] for row in conn.execute("SELECT id FROM players").fetchall()
        }
        new_players = [p for p in players if p["id"] not in existing_ids]
        logger.info("  Players: %d total, %d new", len(players), len(new_players))
        player_count = _bulk_insert(conn, "players", new_players, PLAYER_COLS)
        logger.info("  %-25s %8d rows (inserted)", "players", player_count)

        # New matches go in as plain inserts (IDs are guaranteed new).
        # _load_tables handles venue/series derivation in the correct order.
        _load_tables(conn, accum)
    finally:
        conn.close()

    elapsed = time.monotonic() - t0
    logger.info("=== Update complete in %.1f seconds ===", elapsed)
    logger.info("  New matches loaded: %d", len(accum["matches"]))


def run_enrich(db_path: str | None = None, csv_path: str | None = None) -> None:
    """Enrich players with batting/bowling style metadata from cricketdata.

    Downloads player_meta.csv (from the cricketdata R package) and updates
    the players table with batting_style, bowling_style, playing_role, plus
    derived columns bowling_style_broad (Pace/Spin) and bowling_style_arm.

    Args:
        db_path: Override DB path. Uses DUCKWORTH_MCP_DB env var or default if None.
        csv_path: Path to a local player_meta.csv. Downloads if None.
    """
    import os

    if db_path:
        os.environ["DUCKWORTH_MCP_DB"] = db_path

    t0 = time.monotonic()
    logger.info("=== Cricket MCP: Player Enrichment ===")

    # Step 1: Get the CSV
    if csv_path:
        meta_csv = Path(csv_path)
        if not meta_csv.exists():
            logger.error("CSV file not found: %s", csv_path)
            return
        logger.info("Using local CSV: %s", meta_csv)
    else:
        data_dir = get_db_path().parent
        logger.info("--- Step 1: Download player_meta.csv ---")
        meta_csv = download_player_meta(data_dir)

    # Step 2: Ensure columns exist (for DBs created before enrichment was added)
    db_file = get_db_path()
    if not db_file.exists():
        logger.error("Database not found at %s. Run 'ingest' first.", db_file)
        return

    conn = duckdb.connect(str(db_file), read_only=False)
    try:
        _ensure_enrichment_columns(conn)

        # Step 3: Load CSV into temp table and update players
        logger.info("--- Step 2: Load player_meta.csv ---")
        _load_player_meta(conn, meta_csv)

        # Step 4: Derive broad/arm bowling style columns
        logger.info("--- Step 3: Derive bowling style classifications ---")
        _derive_bowling_styles(conn)

        # Step 5: Derive venue countries from home-team heuristic
        logger.info("--- Step 4: Derive venue countries ---")
        _enrich_venue_countries(conn)

        # Step 6: Re-derive player countries (match-based strategies fill gaps
        # not covered by player_meta.csv, and vice versa)
        logger.info("--- Step 5: Derive player countries ---")
        _derive_player_countries(conn)

        # Step 7: Populate milestone career counts
        logger.info("--- Step 6: Populate milestone career counts ---")
        _enrich_milestone_career_counts(conn)

    finally:
        conn.close()

    elapsed = time.monotonic() - t0
    logger.info("=== Enrichment complete in %.1f seconds ===", elapsed)


def _ensure_enrichment_columns(conn: duckdb.DuckDBPyConnection) -> None:
    """Add bowling_style_broad and bowling_style_arm columns if missing."""
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'players'"
        ).fetchall()
    }
    for col in ("bowling_style_broad", "bowling_style_arm"):
        if col not in existing:
            conn.execute(f"ALTER TABLE players ADD COLUMN {col} VARCHAR")
            logger.info("  Added column players.%s", col)


def _load_player_meta(conn: duckdb.DuckDBPyConnection, csv_path: Path) -> None:
    """Load player_meta.csv and update players table.

    The CSV has columns: cricinfo_id, cricsheet_id, unique_name, full_name,
    name, country, dob, batting_style, bowling_style, birthplace, playing_role.

    Joins on cricsheet_id = players.id. Only updates non-NULL values.
    """
    # Load CSV into a temp table using DuckDB's native CSV reader
    conn.execute("DROP TABLE IF EXISTS _tmp_player_meta")
    conn.execute(f"""
        CREATE TEMP TABLE _tmp_player_meta AS
        SELECT * FROM read_csv('{csv_path}',
            header = true,
            auto_detect = true,
            null_padding = true
        )
    """)

    # Detect the ID column name (cricsheet_id, player_id, or identifier)
    meta_cols = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = '_tmp_player_meta'"
        ).fetchall()
    }
    id_col = None
    for candidate in ("cricsheet_id", "player_id", "identifier"):
        if candidate in meta_cols:
            id_col = candidate
            break

    if not id_col:
        logger.error(
            "Cannot find ID column in player_meta.csv. Expected one of: cricsheet_id, player_id, identifier. Found: %s",
            meta_cols,
        )
        return

    total_csv = conn.execute("SELECT COUNT(*) FROM _tmp_player_meta").fetchone()[0]
    logger.info("  Loaded %d rows from player_meta.csv (ID column: %s)", total_csv, id_col)

    # Deduplicate: keep one row per cricsheet_id
    conn.execute(f"""
        CREATE TEMP TABLE _tmp_meta_dedup AS
        SELECT * FROM _tmp_player_meta
        QUALIFY ROW_NUMBER() OVER (PARTITION BY {id_col} ORDER BY (SELECT NULL)) = 1
    """)

    # Update batting_style (validate: must contain 'bat', not bowling-style values)
    if "batting_style" in meta_cols:
        result = conn.execute(f"""
            UPDATE players
            SET batting_hand = m.batting_style
            FROM _tmp_meta_dedup m
            WHERE players.id = m.{id_col}
              AND m.batting_style IS NOT NULL
              AND TRIM(m.batting_style) != ''
              AND TRIM(m.batting_style) != 'NA'
              AND LOWER(m.batting_style) LIKE '%bat%'
        """).fetchone()
        count = result[0] if result else 0
        logger.info("  Updated batting_hand for %d players", count)

    # Update bowling_style
    if "bowling_style" in meta_cols:
        result = conn.execute(f"""
            UPDATE players
            SET bowling_style = m.bowling_style
            FROM _tmp_meta_dedup m
            WHERE players.id = m.{id_col}
              AND m.bowling_style IS NOT NULL
              AND TRIM(m.bowling_style) != ''
              AND TRIM(m.bowling_style) != 'NA'
        """).fetchone()
        count = result[0] if result else 0
        logger.info("  Updated bowling_style for %d players", count)

    # Update playing_role
    if "playing_role" in meta_cols:
        result = conn.execute(f"""
            UPDATE players
            SET playing_role = m.playing_role
            FROM _tmp_meta_dedup m
            WHERE players.id = m.{id_col}
              AND m.playing_role IS NOT NULL
              AND TRIM(m.playing_role) != ''
              AND TRIM(m.playing_role) != 'NA'
        """).fetchone()
        count = result[0] if result else 0
        logger.info("  Updated playing_role for %d players", count)

    # Update country from player_meta.csv (fills gaps not covered by match-based derivation)
    if "country" in meta_cols:
        result = conn.execute(f"""
            UPDATE players
            SET country = m.country
            FROM _tmp_meta_dedup m
            WHERE players.id = m.{id_col}
              AND players.country IS NULL
              AND m.country IS NOT NULL
              AND TRIM(m.country) != ''
              AND TRIM(m.country) != 'NA'
        """).fetchone()
        count = result[0] if result else 0
        logger.info("  Updated country for %d players from player_meta.csv", count)

    # Normalize batting_hand values to consistent format
    conn.execute("""
        UPDATE players SET batting_hand = 'Right hand Bat'
        WHERE LOWER(batting_hand) IN ('right-hand bat', 'right hand bat')
          AND batting_hand != 'Right hand Bat'
    """)
    conn.execute("""
        UPDATE players SET batting_hand = 'Left hand Bat'
        WHERE LOWER(batting_hand) IN ('left-hand bat', 'left hand bat')
          AND batting_hand != 'Left hand Bat'
    """)
    # Clear any invalid batting_hand values (bowling styles that leaked in)
    result = conn.execute("""
        UPDATE players SET batting_hand = NULL
        WHERE batting_hand IS NOT NULL AND LOWER(batting_hand) NOT LIKE '%bat%'
    """).fetchone()
    cleared = result[0] if result else 0
    if cleared:
        logger.warning("  Cleared %d invalid batting_hand values (bad CSV data)", cleared)

    # Clean up
    conn.execute("DROP TABLE IF EXISTS _tmp_meta_dedup")
    conn.execute("DROP TABLE IF EXISTS _tmp_player_meta")


def _derive_bowling_styles(conn: duckdb.DuckDBPyConnection) -> None:
    """Derive bowling_style_broad (Pace/Spin) and bowling_style_arm from bowling_style.

    Classification rules:
    - Pace: contains 'fast', or contains 'medium' without spin-related qualifiers
    - Spin: contains 'spin', 'orthodox', 'break', or 'chinaman'
    - bowling_style_arm combines the broad classification with arm (left/right)
    """
    # bowling_style_broad: Pace or Spin
    conn.execute("""
        UPDATE players
        SET bowling_style_broad = CASE
            WHEN bowling_style IS NULL THEN NULL
            WHEN LOWER(bowling_style) LIKE '%fast%' THEN 'Pace'
            WHEN LOWER(bowling_style) LIKE '%medium%'
                 AND LOWER(bowling_style) NOT LIKE '%orthodox%'
                 AND LOWER(bowling_style) NOT LIKE '%spin%'
                 AND LOWER(bowling_style) NOT LIKE '%break%' THEN 'Pace'
            WHEN LOWER(bowling_style) LIKE '%spin%' THEN 'Spin'
            WHEN LOWER(bowling_style) LIKE '%orthodox%' THEN 'Spin'
            WHEN LOWER(bowling_style) LIKE '%break%' THEN 'Spin'
            WHEN LOWER(bowling_style) LIKE '%chinaman%' THEN 'Spin'
            ELSE NULL
        END
        WHERE bowling_style IS NOT NULL
    """)

    # bowling_style_arm: Left-arm Pace, Right-arm Pace, Left-arm Spin, Right-arm Spin
    conn.execute("""
        UPDATE players
        SET bowling_style_arm = CASE
            WHEN bowling_style_broad = 'Pace' AND LOWER(bowling_style) LIKE '%left%'
                THEN 'Left-arm Pace'
            WHEN bowling_style_broad = 'Pace'
                THEN 'Right-arm Pace'
            WHEN bowling_style_broad = 'Spin' AND LOWER(bowling_style) LIKE '%left%'
                THEN 'Left-arm Spin'
            WHEN bowling_style_broad = 'Spin'
                THEN 'Right-arm Spin'
            ELSE NULL
        END
        WHERE bowling_style_broad IS NOT NULL
    """)

    # Log results
    stats = conn.execute("""
        SELECT
            COUNT(*) FILTER (WHERE batting_hand IS NOT NULL) AS with_batting,
            COUNT(*) FILTER (WHERE bowling_style IS NOT NULL) AS with_bowling,
            COUNT(*) FILTER (WHERE bowling_style_broad IS NOT NULL) AS with_broad,
            COUNT(*) FILTER (WHERE playing_role IS NOT NULL) AS with_role
        FROM players
    """).fetchone()
    logger.info(
        "  Players with: batting_hand=%d, bowling_style=%d, bowling_style_broad=%d, playing_role=%d",
        stats[0],
        stats[1],
        stats[2],
        stats[3],
    )


def _enrich_milestone_career_counts(conn: duckdb.DuckDBPyConnection) -> int:
    """Populate milestones.career_count with the running count per player per milestone type.

    For each milestone row, career_count becomes the Nth occurrence of that
    milestone_type for that player, ordered chronologically by match start_date
    (with innings_id as tie-breaker within a match).

    E.g. if a player has 3 centuries, they get career_count = 1, 2, 3 in date order.
    """
    result = conn.execute("""
        UPDATE milestones
        SET career_count = sub.rn
        FROM (
            SELECT mil.id,
                   ROW_NUMBER() OVER (
                       PARTITION BY mil.player_id, mil.milestone_type
                       ORDER BY m.start_date, mil.innings_id
                   ) AS rn
            FROM milestones mil
            JOIN matches m ON m.id = mil.match_id
        ) sub
        WHERE milestones.id = sub.id
    """).fetchone()
    count = result[0] if result else 0
    logger.info("  Updated career_count for %d milestones", count)
    return count
