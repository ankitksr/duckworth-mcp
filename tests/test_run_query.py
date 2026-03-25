"""Tests for run_query guardrails and safety checks."""

from __future__ import annotations

from duckworth_mcp.tools.run_query import run_query


def test_select_works(seeded_db):
    """Basic SELECT should succeed."""
    result = run_query("SELECT id, name FROM players ORDER BY name LIMIT 2")
    assert "error" not in result
    assert result["row_count"] == 2


def test_cte_works(seeded_db):
    """WITH (CTE) queries should be allowed."""
    result = run_query("""
        WITH indian_players AS (
            SELECT id, name FROM players WHERE country = 'India'
        )
        SELECT * FROM indian_players
    """)
    assert "error" not in result
    assert result["row_count"] == 2


def test_insert_rejected(seeded_db):
    """INSERT should be blocked."""
    result = run_query("INSERT INTO players (id, name) VALUES ('x', 'X')")
    assert "error" in result
    assert "SELECT" in result["error"] or "not permitted" in result["error"].lower() or "Only" in result["error"]


def test_drop_rejected(seeded_db):
    """DROP should be blocked."""
    result = run_query("DROP TABLE players")
    assert "error" in result


def test_multiple_statements_rejected(seeded_db):
    """Multiple statements separated by semicolons should be rejected or fail."""
    result = run_query("SELECT 1; DROP TABLE players")
    # Either the regex catches DROP, or DuckDB rejects multiple statements
    assert "error" in result


def test_create_rejected(seeded_db):
    """CREATE TABLE should be blocked."""
    result = run_query("CREATE TABLE evil (id INT)")
    assert "error" in result


def test_limit_capping(seeded_db):
    """Row limit should be capped at 500."""
    result = run_query("SELECT * FROM players", limit=1000)
    assert "error" not in result
    # With only 4 rows, we just verify it doesn't blow up
    assert result["row_count"] <= 500


def test_parameterized_query(seeded_db):
    """Parameterized queries should work."""
    result = run_query(
        "SELECT name FROM players WHERE country = ?",
        params=["India"],
    )
    assert "error" not in result
    assert result["row_count"] == 2
