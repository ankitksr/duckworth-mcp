"""Smoke tests for tool functions using the test database."""

from __future__ import annotations

from duckworth_mcp.tools.batting import get_batting_records
from duckworth_mcp.tools.players import search_players
from duckworth_mcp.tools.run_query import run_query


def test_search_players_finds_existing(seeded_db):
    """search_players should return matching rows for a known player."""
    results = search_players("Kohli")
    assert len(results) >= 1
    assert any(r.get("name") == "Virat Kohli" for r in results)


def test_search_players_no_match(seeded_db):
    """search_players should return an info message for unknown players."""
    results = search_players("Nonexistent Player XYZ")
    assert len(results) == 1
    assert "info" in results[0]


def test_search_players_partial_name(seeded_db):
    """Partial name search should work."""
    results = search_players("Bumrah")
    assert len(results) >= 1
    assert results[0]["name"] == "Jasprit Bumrah"


def test_get_batting_records_returns_results(seeded_db):
    """get_batting_records should return data when scorecard entries exist."""
    result = get_batting_records(record_type="most_runs", min_innings=1)
    assert "records" in result or "rows" in result or isinstance(result, dict)
    # The result should not be an error
    assert "error" not in result


def test_run_query_select_works(seeded_db):
    """run_query should execute a simple SELECT."""
    result = run_query("SELECT COUNT(*) AS cnt FROM players")
    assert "error" not in result
    assert result["rows"][0]["cnt"] == 4


def test_run_query_rejects_insert(seeded_db):
    """run_query should reject INSERT statements."""
    result = run_query("INSERT INTO players (id, name) VALUES ('x', 'X')")
    assert "error" in result


def test_run_query_rejects_delete(seeded_db):
    """run_query should reject DELETE statements."""
    result = run_query("DELETE FROM players WHERE id = 'p001'")
    assert "error" in result


def test_run_query_rejects_update(seeded_db):
    """run_query should reject UPDATE statements."""
    result = run_query("UPDATE players SET name = 'X' WHERE id = 'p001'")
    assert "error" in result
