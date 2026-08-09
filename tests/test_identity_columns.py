"""Regression tests for stable player identity columns."""

from __future__ import annotations

import duckdb

from duckworth_mcp.db import init_db
from duckworth_mcp.tools.matchups import get_matchup
from duckworth_mcp.tools.potm import get_potm_leaderboard


def test_get_potm_leaderboard_uses_player_ids_for_duplicate_names(patched_db):
    """POTM awards should not duplicate across homonymous players."""
    conn = patched_db
    conn.execute("""
        INSERT INTO players (id, name, unique_name, country)
        VALUES
            ('p001', 'Rashid Khan', 'Rashid Khan (AFG)', 'Afghanistan'),
            ('p002', 'Rashid Khan', 'Rashid Khan (ENG)', 'England')
    """)
    conn.execute("""
        INSERT INTO matches (
            id, match_type, gender, team1, team2, start_date,
            player_of_match, player_of_match_id
        )
        VALUES ('m001', 'ODI', 'male', 'Afghanistan', 'England', '2024-01-01', 'Rashid Khan', 'p001')
    """)

    result = get_potm_leaderboard()

    assert len(result["records"]) == 1
    assert result["records"][0]["player_id"] == "p001"
    assert result["records"][0]["name"] == "Rashid Khan (AFG)"
    assert result["records"][0]["total_awards"] == 1


def test_get_matchup_uses_delivery_player_ids_for_duplicate_names(patched_db):
    """Matchup stats should not duplicate when player names collide."""
    conn = patched_db
    conn.execute("""
        INSERT INTO players (id, name, unique_name, country)
        VALUES
            ('p001', 'Rashid Khan', 'Rashid Khan (AFG)', 'Afghanistan'),
            ('p002', 'Rashid Khan', 'Rashid Khan (ENG)', 'England'),
            ('p003', 'Pat Cummins', NULL, 'Australia')
    """)
    conn.execute("""
        INSERT INTO matches (id, match_type, gender, team1, team2, start_date)
        VALUES ('m001', 'ODI', 'male', 'Afghanistan', 'Australia', '2024-01-01')
    """)
    conn.execute("""
        INSERT INTO innings (id, match_id, innings_number, batting_team, bowling_team)
        VALUES ('m001-1', 'm001', 1, 'Afghanistan', 'Australia')
    """)
    conn.execute("""
        INSERT INTO deliveries (
            id, innings_id, match_id, over_number, ball_number,
            batter, batter_id, bowler, bowler_id, non_striker, non_striker_id,
            runs_batter, runs_extras, runs_total
        )
        VALUES
            (1, 'm001-1', 'm001', 0, 1, 'Rashid Khan', 'p001', 'Pat Cummins', 'p003', 'Partner', NULL, 1, 0, 1),
            (2, 'm001-1', 'm001', 0, 2, 'Rashid Khan', 'p001', 'Pat Cummins', 'p003', 'Partner', NULL, 4, 0, 4)
    """)

    result = get_matchup(batter_name="Rashid Khan", min_balls=1)

    assert len(result) == 1
    assert result[0]["batter_id"] == "p001"
    assert result[0]["batter"] == "Rashid Khan (AFG)"
    assert result[0]["runs"] == 5
    assert result[0]["balls"] == 2


def test_init_db_backfills_identity_columns_for_existing_databases(tmp_path, monkeypatch):
    """init_db should add and populate the new identity columns on older databases."""
    db_path = tmp_path / "legacy.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("""
        CREATE TABLE players (
            id VARCHAR PRIMARY KEY,
            name VARCHAR NOT NULL,
            unique_name VARCHAR
        )
    """)
    conn.execute("""
        CREATE TABLE matches (
            id VARCHAR PRIMARY KEY,
            match_type VARCHAR NOT NULL,
            gender VARCHAR NOT NULL,
            team1 VARCHAR NOT NULL,
            team2 VARCHAR NOT NULL,
            player_of_match VARCHAR
        )
    """)
    conn.execute("""
        CREATE TABLE innings (
            id VARCHAR PRIMARY KEY,
            match_id VARCHAR NOT NULL,
            innings_number INTEGER NOT NULL,
            batting_team VARCHAR NOT NULL,
            bowling_team VARCHAR NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE deliveries (
            id BIGINT NOT NULL,
            innings_id VARCHAR NOT NULL,
            match_id VARCHAR NOT NULL,
            over_number INTEGER NOT NULL,
            ball_number INTEGER NOT NULL,
            batter VARCHAR NOT NULL,
            bowler VARCHAR NOT NULL,
            non_striker VARCHAR NOT NULL,
            runs_batter INTEGER NOT NULL,
            runs_extras INTEGER NOT NULL,
            runs_total INTEGER NOT NULL,
            wicket_kind VARCHAR,
            wicket_player_out VARCHAR
        )
    """)
    conn.execute("""
        CREATE TABLE playing_xi (
            match_id VARCHAR NOT NULL,
            team VARCHAR NOT NULL,
            player_id VARCHAR NOT NULL
        )
    """)

    conn.execute("""
        INSERT INTO players (id, name, unique_name)
        VALUES
            ('p001', 'Rashid Khan', 'Rashid Khan (AFG)'),
            ('p002', 'Pat Cummins', NULL),
            ('p003', 'Partner', NULL)
    """)
    conn.execute("""
        INSERT INTO matches (id, match_type, gender, team1, team2, player_of_match)
        VALUES ('m001', 'ODI', 'male', 'Afghanistan', 'Australia', 'Rashid Khan')
    """)
    conn.execute("""
        INSERT INTO innings (id, match_id, innings_number, batting_team, bowling_team)
        VALUES ('m001-1', 'm001', 1, 'Afghanistan', 'Australia')
    """)
    conn.execute("""
        INSERT INTO deliveries (
            id, innings_id, match_id, over_number, ball_number,
            batter, bowler, non_striker, runs_batter, runs_extras, runs_total,
            wicket_kind, wicket_player_out
        )
        VALUES (1, 'm001-1', 'm001', 0, 1, 'Rashid Khan', 'Pat Cummins', 'Partner', 0, 0, 0, 'bowled', 'Rashid Khan')
    """)
    conn.execute("""
        INSERT INTO playing_xi (match_id, team, player_id)
        VALUES
            ('m001', 'Afghanistan', 'p001'),
            ('m001', 'Afghanistan', 'p003'),
            ('m001', 'Australia', 'p002')
    """)
    conn.close()

    monkeypatch.setenv("DUCKWORTH_MCP_DB", str(db_path))
    init_db()

    conn = duckdb.connect(str(db_path), read_only=True)
    delivery = conn.execute("""
        SELECT batter_id, bowler_id, non_striker_id, wicket_player_out_id
        FROM deliveries
    """).fetchone()
    match = conn.execute("SELECT player_of_match_id FROM matches").fetchone()
    conn.close()

    assert delivery == ("p001", "p002", "p003", "p001")
    assert match == ("p001",)
