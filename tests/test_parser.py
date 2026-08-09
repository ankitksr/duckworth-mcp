"""Tests for the Cricsheet JSON parser."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from duckworth_mcp.ingest.parser import parse_match


def _write_match_json(data: dict, match_id: str = "9999999") -> Path:
    """Write a match dict to a temp JSON file and return the path."""
    tmp = Path(tempfile.mkdtemp()) / f"{match_id}.json"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    return tmp


def _minimal_match_data() -> dict:
    """Build a minimal valid Cricsheet-format match JSON."""
    return {
        "info": {
            "match_type": "ODI",
            "gender": "male",
            "teams": ["India", "Australia"],
            "dates": ["2024-01-15"],
            "season": "2023/24",
            "venue": "Wankhede Stadium",
            "city": "Mumbai",
            "balls_per_over": 6,
            "toss": {"winner": "India", "decision": "bat"},
            "outcome": {"winner": "India", "by": {"runs": 50}},
            "registry": {
                "people": {
                    "V Kohli": "p001",
                    "KL Rahul": "p002",
                    "P Cummins": "p003",
                    "S Smith": "p004",
                }
            },
            "players": {
                "India": ["V Kohli", "KL Rahul"],
                "Australia": ["P Cummins", "S Smith"],
            },
        },
        "innings": [
            {
                "team": "India",
                "overs": [
                    {
                        "over": 0,
                        "deliveries": [
                            {
                                "batter": "V Kohli",
                                "bowler": "P Cummins",
                                "non_striker": "KL Rahul",
                                "runs": {"batter": 4, "extras": 0, "total": 4},
                            },
                            {
                                "batter": "V Kohli",
                                "bowler": "P Cummins",
                                "non_striker": "KL Rahul",
                                "runs": {"batter": 0, "extras": 0, "total": 0},
                            },
                        ],
                    }
                ],
            }
        ],
    }


def test_parse_match_returns_expected_keys():
    """parse_match should return a dict with all expected top-level keys."""
    path = _write_match_json(_minimal_match_data())
    result = parse_match(path)
    assert result is not None
    expected_keys = {
        "match",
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
    }
    assert set(result.keys()) == expected_keys


def test_parse_match_extracts_match_info():
    """Match record should contain correct team and type info."""
    path = _write_match_json(_minimal_match_data())
    result = parse_match(path)
    match = result["match"]
    assert match["match_type"] == "ODI"
    assert match["team1"] == "India"
    assert match["team2"] == "Australia"
    assert match["outcome_winner"] == "India"
    assert match["player_of_match_id"] is None


def test_parse_match_deliveries():
    """Deliveries should be parsed with correct run totals."""
    path = _write_match_json(_minimal_match_data())
    result = parse_match(path)
    deliveries = result["deliveries"]
    assert len(deliveries) == 2
    assert deliveries[0]["runs_batter"] == 4
    assert deliveries[1]["runs_batter"] == 0
    assert deliveries[0]["batter_id"] == "p001"
    assert deliveries[0]["bowler_id"] == "p003"
    assert deliveries[0]["non_striker_id"] == "p002"


def test_parse_match_no_deliveries():
    """A match with innings but no overs should not crash."""
    data = _minimal_match_data()
    data["innings"] = [{"team": "India", "overs": []}]
    path = _write_match_json(data)
    result = parse_match(path)
    assert result is not None
    assert result["deliveries"] == []


def test_parse_match_with_extras():
    """Extras (wides, noballs) should be captured on the delivery."""
    data = _minimal_match_data()
    data["innings"][0]["overs"][0]["deliveries"].append(
        {
            "batter": "V Kohli",
            "bowler": "P Cummins",
            "non_striker": "KL Rahul",
            "runs": {"batter": 0, "extras": 1, "total": 1},
            "extras": {"wides": 1},
        }
    )
    path = _write_match_json(data)
    result = parse_match(path)
    wide_delivery = result["deliveries"][-1]
    assert wide_delivery["extras_type"] == "wides"
    assert wide_delivery["extras_runs"] == 1


def test_parse_match_with_wicket():
    """Wickets should be recorded on the delivery and batting scorecard."""
    data = _minimal_match_data()
    data["innings"][0]["overs"][0]["deliveries"][1]["wickets"] = [{"kind": "bowled", "player_out": "V Kohli"}]
    path = _write_match_json(data)
    result = parse_match(path)
    del_with_wicket = result["deliveries"][1]
    assert del_with_wicket["wicket_kind"] == "bowled"
    assert del_with_wicket["wicket_player_out"] == "V Kohli"
    assert del_with_wicket["wicket_player_out_id"] == "p001"

    # Batting scorecard should mark the player as out
    kohli_sc = [b for b in result["batting_scorecard"] if b["player_id"] == "p001"]
    assert len(kohli_sc) == 1
    assert kohli_sc[0]["not_out"] is False
    assert kohli_sc[0]["dismissal_kind"] == "bowled"


def test_parse_match_playing_xi():
    """Playing XI should be extracted from the match info."""
    path = _write_match_json(_minimal_match_data())
    result = parse_match(path)
    xi = result["playing_xi"]
    assert len(xi) == 4  # 2 per team
    teams = {r["team"] for r in xi}
    assert teams == {"India", "Australia"}


def test_parse_match_with_player_of_match_id():
    """Player of the match should be resolved to a stable player ID when present."""
    data = _minimal_match_data()
    data["info"]["player_of_match"] = ["V Kohli"]
    path = _write_match_json(data)
    result = parse_match(path)
    assert result["match"]["player_of_match"] == "V Kohli"
    assert result["match"]["player_of_match_id"] == "p001"


def test_parse_invalid_json_returns_none():
    """An invalid JSON file should return None, not raise."""
    tmp = Path(tempfile.mkdtemp()) / "bad.json"
    tmp.write_text("not valid json{{{", encoding="utf-8")
    assert parse_match(tmp) is None
