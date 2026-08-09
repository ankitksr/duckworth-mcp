"""Shared fixtures for duckworth-mcp tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import duckdb
import pytest

SCHEMA_SQL = (Path(__file__).parent.parent / "src" / "duckworth_mcp" / "ingest" / "schema.sql").read_text()
INDEXES_SQL = (Path(__file__).parent.parent / "src" / "duckworth_mcp" / "ingest" / "indexes.sql").read_text()


@pytest.fixture()
def test_db():
    """In-memory DuckDB with the full schema applied."""
    conn = duckdb.connect(":memory:")
    conn.execute(SCHEMA_SQL)
    yield conn
    conn.close()


@pytest.fixture()
def patched_db(test_db):
    """Patch get_connection so all tool/query calls use the test DB.

    Returns the in-memory connection for direct inspection.
    """

    def _fake_get_connection(*, read_only: bool = True):
        return test_db

    with (
        patch("duckworth_mcp.db.get_connection", side_effect=_fake_get_connection),
        patch("duckworth_mcp.tools.run_query.get_connection", side_effect=_fake_get_connection),
        patch("duckworth_mcp.db.query") as mock_query,
        patch("duckworth_mcp.db.query_one") as mock_query_one,
    ):
        # Wire up query/query_one to use the test connection directly
        def _query(sql, params=None):
            result = test_db.execute(sql, params or [])
            columns = [desc[0] for desc in result.description]
            return [dict(zip(columns, row, strict=False)) for row in result.fetchall()]

        def _query_one(sql, params=None):
            rows = _query(sql, params)
            return rows[0] if rows else None

        mock_query.side_effect = _query
        mock_query_one.side_effect = _query_one

        yield test_db


@pytest.fixture()
def seeded_db(patched_db):
    """Patched DB with realistic test data inserted."""
    conn = patched_db

    # Players
    conn.execute("""
        INSERT INTO players (id, name, batting_hand, bowling_style, playing_role, country)
        VALUES
            ('p001', 'Virat Kohli', 'Right hand bat', NULL, 'Batter', 'India'),
            ('p002', 'Jasprit Bumrah', 'Right hand bat', 'Right arm fast', 'Bowler', 'India'),
            ('p003', 'Pat Cummins', 'Right hand bat', 'Right arm fast', 'Bowler', 'Australia'),
            ('p004', 'Steve Smith', 'Right hand bat', 'Right arm legbreak', 'Batter', 'Australia')
    """)

    # Venue
    conn.execute("""
        INSERT INTO venues (id, name, city, country)
        VALUES (1, 'Melbourne Cricket Ground', 'Melbourne', 'Australia')
    """)

    # Match
    conn.execute("""
        INSERT INTO matches (id, match_type, gender, team1, team2, season, start_date,
                             venue, city, venue_id, event_name, outcome_winner,
                             outcome_by_type, outcome_by_amount, toss_winner, toss_decision,
                             player_of_match, player_of_match_id)
        VALUES ('m001', 'Test', 'male', 'India', 'Australia', '2024/25', '2024-12-26',
                'Melbourne Cricket Ground', 'Melbourne', 1, 'Border-Gavaskar Trophy',
                'India', 'runs', 73, 'Australia', 'bat', 'Virat Kohli', 'p001')
    """)

    # Innings
    conn.execute("""
        INSERT INTO innings (id, match_id, innings_number, batting_team, bowling_team,
                             total_runs, total_wickets, total_overs)
        VALUES
            ('m001-1', 'm001', 1, 'India', 'Australia', 250, 10, 80.3),
            ('m001-2', 'm001', 2, 'Australia', 'India', 177, 10, 60.1)
    """)

    # Deliveries (small sample)
    conn.execute("""
        INSERT INTO deliveries (id, innings_id, match_id, over_number, ball_number,
                                batter, batter_id, bowler, bowler_id, non_striker, non_striker_id,
                                runs_batter, runs_extras, runs_total)
        VALUES
            (1, 'm001-1', 'm001', 0, 1, 'Virat Kohli', 'p001', 'Pat Cummins', 'p003', 'Other Batter', NULL, 4, 0, 4),
            (2, 'm001-1', 'm001', 0, 2, 'Virat Kohli', 'p001', 'Pat Cummins', 'p003', 'Other Batter', NULL, 0, 0, 0),
            (3, 'm001-1', 'm001', 0, 3, 'Virat Kohli', 'p001', 'Pat Cummins', 'p003', 'Other Batter', NULL, 1, 0, 1),
            (4, 'm001-2', 'm001', 0, 1, 'Steve Smith', 'p004', 'Jasprit Bumrah', 'p002', 'Other Batter', NULL, 0, 0, 0)
    """)

    # Batting scorecard
    conn.execute("""
        INSERT INTO batting_scorecard (id, innings_id, match_id, player_id, batting_position,
                                       runs, balls_faced, fours, sixes, strike_rate, not_out)
        VALUES
            ('m001-1-bat-p001', 'm001-1', 'm001', 'p001', 1, 82, 150, 8, 2, 54.67, false),
            ('m001-2-bat-p004', 'm001-2', 'm001', 'p004', 1, 45, 100, 5, 0, 45.0, false)
    """)

    # Bowling scorecard
    conn.execute("""
        INSERT INTO bowling_scorecard (id, innings_id, match_id, player_id, overs, maidens,
                                       runs_conceded, wickets, economy, dot_balls)
        VALUES
            ('m001-1-bowl-p003', 'm001-1', 'm001', 'p003', 20.0, 4, 55, 3, 2.75, 60),
            ('m001-2-bowl-p002', 'm001-2', 'm001', 'p002', 18.0, 5, 38, 5, 2.11, 70)
    """)

    yield conn
