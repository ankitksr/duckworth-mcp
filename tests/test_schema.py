"""Tests for schema creation and table structure."""

from __future__ import annotations

import duckdb

from tests.conftest import INDEXES_SQL, SCHEMA_SQL

EXPECTED_TABLES = {
    "players",
    "venues",
    "matches",
    "innings",
    "deliveries",
    "series",
    "batting_scorecard",
    "bowling_scorecard",
    "partnerships",
    "fall_of_wickets",
    "milestones",
    "drs_reviews",
    "playing_xi",
    "match_officials",
}


def test_schema_creates_all_tables():
    """schema.sql should create all 14 tables without error."""
    conn = duckdb.connect(":memory:")
    conn.execute(SCHEMA_SQL)
    tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    conn.close()
    assert tables == EXPECTED_TABLES


def test_table_count():
    """Exactly 14 tables should exist after schema creation."""
    conn = duckdb.connect(":memory:")
    conn.execute(SCHEMA_SQL)
    count = conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'main'").fetchone()[0]
    conn.close()
    assert count == 14


def test_indexes_run_without_error():
    """indexes.sql should execute cleanly on top of the schema."""
    conn = duckdb.connect(":memory:")
    conn.execute(SCHEMA_SQL)
    conn.execute(INDEXES_SQL)
    conn.close()


def test_schema_is_idempotent():
    """Running schema.sql twice should not raise (IF NOT EXISTS)."""
    conn = duckdb.connect(":memory:")
    conn.execute(SCHEMA_SQL)
    conn.execute(SCHEMA_SQL)
    tables = {row[0] for row in conn.execute("SHOW TABLES").fetchall()}
    conn.close()
    assert tables == EXPECTED_TABLES
