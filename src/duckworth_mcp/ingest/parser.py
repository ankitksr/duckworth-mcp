"""Cricsheet JSON parser.

Parses individual match JSON files into flat dicts ready for DuckDB bulk insertion.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, datetime
from pathlib import Path  # noqa: TC003 — used at runtime
from typing import Any

logger = logging.getLogger(__name__)

# Wicket kinds that credit the bowler
BOWLER_WICKETS = frozenset(
    {
        "bowled",
        "caught",
        "caught and bowled",
        "lbw",
        "stumped",
        "hit wicket",
    }
)

# All valid dismissal types
DISMISSAL_TYPES = frozenset(
    {
        "bowled",
        "caught",
        "caught and bowled",
        "lbw",
        "run out",
        "stumped",
        "hit wicket",
        "retired hurt",
        "retired out",
        "handled the ball",
        "obstructing the field",
        "timed out",
        "hit the ball twice",
    }
)

# Extras that do NOT count as balls faced by the batter
NOT_BALLS_FACED = frozenset({"wides"})

# Extras that are NOT charged to the bowler
NOT_BOWLER_RUNS = frozenset({"byes", "legbyes"})


def _match_id_from_path(filepath: Path) -> str:
    """Extract match ID from filename (e.g. '1234567.json' -> '1234567')."""
    return filepath.stem


def _get_registry(info: dict[str, Any]) -> dict[str, str]:
    """Build name -> Cricsheet ID mapping from info.registry.people."""
    registry = info.get("registry", {})
    return registry.get("people", {})


def _over_ball_display(over: int, ball: int) -> float:
    """Convert over + ball to display format: over.ball (e.g. 12.3)."""
    return over + ball / 10


def _format_overs(completed_overs: int, remaining_balls: int) -> float:
    """Format overs for display: completed.remaining (e.g. 10.3)."""
    return completed_overs + remaining_balls / 10


def _extract_extras(delivery: dict[str, Any]) -> tuple[str | None, int]:
    """Extract primary extras type and total extras runs from a delivery.

    Returns (primary_type, total_runs). When multiple extras coexist (e.g.
    noball + byes), wides/noballs take priority as the primary type since they
    determine ball legality. Total runs is the sum across all extras types.
    """
    extras = delivery.get("extras", {})
    if not extras:
        return None, 0
    total = sum(extras.values())
    # Legality-affecting types take precedence
    for priority in ("wides", "noballs"):
        if priority in extras:
            return priority, total
    return next(iter(extras)), total


def _is_legal_delivery(extras_type: str | None) -> bool:
    """A delivery is legal if it's not a wide or no-ball."""
    return extras_type not in ("wides", "noballs")


def _extract_wickets(delivery: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract wicket information from a delivery."""
    return delivery.get("wickets", [])


def _fielder_names(wicket: dict[str, Any]) -> str:
    """Extract comma-separated fielder names from a wicket dict."""
    fielders = wicket.get("fielders", [])
    names: list[str] = []
    for f in fielders:
        if isinstance(f, dict):
            names.append(f.get("name", ""))
        elif isinstance(f, str):
            names.append(f)
    return ", ".join(n for n in names if n)


def _fielder_ids_json(wicket: dict[str, Any], registry: dict[str, str]) -> str | None:
    """Extract fielder player IDs as a JSON array string."""
    fielders = wicket.get("fielders", [])
    ids: list[str] = []
    for f in fielders:
        name = f.get("name", "") if isinstance(f, dict) else f
        if name:
            pid = registry.get(name)
            if pid:
                ids.append(pid)
    return json.dumps(ids) if ids else None


def parse_match(filepath: Path) -> dict[str, Any] | None:
    """Parse a single Cricsheet JSON match file.

    Returns a dict with keys: match, innings, deliveries, batting_scorecard,
    bowling_scorecard, partnerships, fall_of_wickets, milestones, drs_reviews,
    playing_xi.

    Returns None if the file cannot be parsed.
    """
    try:
        data = json.loads(filepath.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Failed to read %s: %s", filepath, e)
        return None

    info = data.get("info", {})
    innings_data = data.get("innings", [])
    match_id = _match_id_from_path(filepath)
    registry = _get_registry(info)
    teams = info.get("teams", [])

    # -- Match record --
    dates = info.get("dates", [])
    start_date = dates[0] if dates else None
    end_date = dates[-1] if dates else None

    outcome = info.get("outcome", {})
    outcome_winner = outcome.get("winner")
    outcome_result = outcome.get("result")  # draw, tie, no result
    outcome_method = outcome.get("method")  # D/L, VJD

    outcome_by_type: str | None = None
    outcome_by_amount: int | None = None
    by = outcome.get("by", {})
    if by:
        # {"runs": 73} or {"wickets": 5} or {"innings": 1}
        for k, v in by.items():
            outcome_by_type = k
            outcome_by_amount = v
            break

    event = info.get("event", {})
    pom = info.get("player_of_match", [])

    match_record = {
        "id": match_id,
        "match_type": info.get("match_type"),
        "gender": info.get("gender"),
        "team1": teams[0] if len(teams) > 0 else None,
        "team2": teams[1] if len(teams) > 1 else None,
        "season": info.get("season"),
        "start_date": start_date,
        "end_date": end_date,
        "venue": info.get("venue"),
        "city": info.get("city"),
        "venue_id": None,  # resolved during load
        "event_name": event.get("name") if isinstance(event, dict) else event,
        "event_match_number": event.get("match_number") if isinstance(event, dict) else None,
        "event_group": event.get("group") if isinstance(event, dict) else None,
        "balls_per_over": info.get("balls_per_over", 6),
        "outcome_winner": outcome_winner,
        "outcome_by_type": outcome_by_type,
        "outcome_by_amount": outcome_by_amount,
        "outcome_result": outcome_result,
        "outcome_method": outcome_method,
        "toss_winner": info.get("toss", {}).get("winner"),
        "toss_decision": info.get("toss", {}).get("decision"),
        "player_of_match": pom[0] if pom else None,
        "player_of_match_id": registry.get(pom[0]) if pom else None,
        "event_stage": event.get("stage") if isinstance(event, dict) else None,
        "ingested_at": datetime.now(UTC).isoformat(),
        "series_id": None,  # derived later
    }

    # -- Playing XI --
    playing_xi_records: list[dict[str, Any]] = []
    players_by_team: dict[str, list[str]] = info.get("players", {})

    for team, player_list in players_by_team.items():
        for idx, player_name in enumerate(player_list):
            player_id = registry.get(player_name)
            if player_id is None:
                logger.warning(
                    "  Match %s: player '%s' (%s) not in registry — "
                    "will be excluded from playing_xi",
                    match_id, player_name, team,
                )
            playing_xi_records.append(
                {
                    "match_id": match_id,
                    "team": team,
                    "player_id": player_id,
                    "is_captain": False,  # updated below
                    "is_keeper": False,  # updated below
                    "batting_position": idx + 1,
                }
            )

    # Captain / keeper flags: Cricsheet v2 JSON does not include captain/keeper
    # annotations. These columns remain FALSE until populated by an external
    # enrichment source (e.g. ESPNcricinfo via cricinfo_id).

    # -- Match officials --
    officials_records: list[dict[str, Any]] = []
    officials_data = info.get("officials", {})
    official_role_map = {
        "umpires": "umpire",
        "tv_umpires": "tv_umpire",
        "reserve_umpires": "reserve_umpire",
        "match_referees": "match_referee",
    }
    for key, role in official_role_map.items():
        for name in officials_data.get(key, []):
            officials_records.append({"match_id": match_id, "name": name, "role": role})

    # -- Process innings --
    all_innings: list[dict[str, Any]] = []
    all_deliveries: list[dict[str, Any]] = []
    all_batting: list[dict[str, Any]] = []
    all_bowling: list[dict[str, Any]] = []
    all_partnerships: list[dict[str, Any]] = []
    all_fow: list[dict[str, Any]] = []
    all_milestones: list[dict[str, Any]] = []
    all_drs: list[dict[str, Any]] = []

    balls_per_over = info.get("balls_per_over", 6)
    delivery_counter = 0

    for inns_idx, inns in enumerate(innings_data):
        inns_num = inns_idx + 1
        innings_id = f"{match_id}-{inns_num}"
        batting_team = inns.get("team", "")
        bowling_team = _other_team(batting_team, teams)

        target = inns.get("target", {})
        is_super_over = inns.get("super_over", False)
        is_declared = inns.get("declared", False) or inns.get("forfeited", False)
        is_forfeited = inns.get("forfeited", False)

        # Accumulators for this innings
        innings_runs = 0
        innings_wickets = 0
        innings_balls = 0  # legal deliveries
        extras_byes = 0
        extras_legbyes = 0
        extras_wides = 0
        extras_noballs = 0
        extras_penalty = 0
        extras_total = 0

        # Per-batter stats: name -> {...}
        batter_stats: dict[str, dict[str, Any]] = {}
        # Per-bowler stats: name -> {...}
        bowler_stats: dict[str, dict[str, Any]] = {}
        # Track batting order
        batting_order: list[str] = []

        # Partnership tracking
        current_pair: list[str] = []  # [batter1, batter2] sorted
        wicket_number = 0
        partnership_runs = 0
        partnership_balls = 0

        overs_data = inns.get("overs", [])

        # Bowler over tracking for maidens
        # bowler -> list of (over_number, runs_in_that_over, legal_balls)
        bowler_over_stats: dict[str, dict[int, dict[str, int]]] = {}

        for over_obj in overs_data:
            over_num = over_obj.get("over", 0)
            deliveries = over_obj.get("deliveries", [])
            ball_in_over = 0

            for del_obj in deliveries:
                batter = del_obj.get("batter", "")
                bowler = del_obj.get("bowler", "")
                non_striker = del_obj.get("non_striker", "")
                runs = del_obj.get("runs", {})
                runs_batter = runs.get("batter", 0)
                runs_extras = runs.get("extras", 0)
                runs_total = runs.get("total", 0)

                extras_type, extras_runs_val = _extract_extras(del_obj)
                is_legal = _is_legal_delivery(extras_type)

                if is_legal:
                    ball_in_over += 1
                    innings_balls += 1

                innings_runs += runs_total

                # Accumulate extras by type (iterate all — a delivery can
                # have multiple extras, e.g. noball + byes)
                for _etype, _eruns in del_obj.get("extras", {}).items():
                    if _etype == "byes":
                        extras_byes += _eruns
                    elif _etype == "legbyes":
                        extras_legbyes += _eruns
                    elif _etype == "wides":
                        extras_wides += _eruns
                    elif _etype == "noballs":
                        extras_noballs += _eruns
                    elif _etype == "penalty":
                        extras_penalty += _eruns
                    extras_total += _eruns

                # -- Batter stats --
                if batter not in batter_stats:
                    batter_stats[batter] = {
                        "runs": 0,
                        "balls_faced": 0,
                        "fours": 0,
                        "sixes": 0,
                        "not_out": True,
                        "dismissal_kind": None,
                        "dismissal_bowler_id": None,
                        "dismissal_fielders": None,
                        "dismissal_text": None,
                    }
                    batting_order.append(batter)

                bs = batter_stats[batter]
                bs["runs"] += runs_batter
                # Balls faced: count all legal deliveries + no-balls, but NOT wides
                if extras_type not in NOT_BALLS_FACED:
                    bs["balls_faced"] += 1
                if runs_batter == 4:
                    bs["fours"] += 1
                if runs_batter == 6:
                    bs["sixes"] += 1

                # -- Bowler stats --
                if bowler not in bowler_stats:
                    bowler_stats[bowler] = {
                        "balls": 0,
                        "runs_conceded": 0,
                        "wickets": 0,
                        "wides": 0,
                        "noballs": 0,
                        "dot_balls": 0,
                    }
                    bowler_over_stats[bowler] = {}

                bw = bowler_stats[bowler]
                # Runs conceded = total minus byes/legbyes (from ALL extras
                # on the delivery, not just the primary type)
                not_bowler = sum(
                    v for k, v in del_obj.get("extras", {}).items()
                    if k in NOT_BOWLER_RUNS
                )
                bowler_runs = runs_total - not_bowler
                bw["runs_conceded"] += bowler_runs

                if is_legal:
                    bw["balls"] += 1
                if extras_type == "wides":
                    bw["wides"] += extras_runs_val
                elif extras_type == "noballs":
                    bw["noballs"] += extras_runs_val

                if runs_total == 0 and is_legal:
                    bw["dot_balls"] += 1

                # Track per-over stats for maiden calculation
                if over_num not in bowler_over_stats[bowler]:
                    bowler_over_stats[bowler][over_num] = {"legal_balls": 0, "runs": 0}
                ovs = bowler_over_stats[bowler][over_num]
                if is_legal:
                    ovs["legal_balls"] += 1
                ovs["runs"] += bowler_runs

                # -- Partnership tracking --
                # Ensure both on-strike batters are tracked
                pair = sorted([batter, non_striker])
                if pair != current_pair:
                    # New pair: first delivery or new partnership after wicket
                    current_pair = pair

                if is_legal or extras_type in ("wides", "noballs"):
                    partnership_runs += runs_total
                    if is_legal:
                        partnership_balls += 1

                # -- Delivery record --
                delivery_counter += 1
                delivery_record = {
                    "id": delivery_counter,
                    "innings_id": innings_id,
                    "match_id": match_id,
                    "over_number": over_num,
                    "ball_number": ball_in_over,
                    "batter": batter,
                    "batter_id": registry.get(batter),
                    "bowler": bowler,
                    "bowler_id": registry.get(bowler),
                    "non_striker": non_striker,
                    "non_striker_id": registry.get(non_striker),
                    "runs_batter": runs_batter,
                    "runs_extras": runs_extras,
                    "runs_total": runs_total,
                    "extras_type": extras_type,
                    "extras_runs": extras_runs_val if extras_type else 0,
                    "wicket_kind": None,
                    "wicket_player_out": None,
                    "wicket_player_out_id": None,
                    "wicket_fielders": None,
                    "review_by": None,
                    "review_umpire": None,
                    "review_batter": None,
                    "review_decision": None,
                    "review_type": None,
                    "review_umpires_call": None,
                }

                # -- Wickets --
                wickets = _extract_wickets(del_obj)
                for w_idx, wicket in enumerate(wickets):
                    kind = wicket.get("kind", "")
                    player_out = wicket.get("player_out", "")
                    fielders_str = _fielder_names(wicket)
                    fielders_json = _fielder_ids_json(wicket, registry)

                    # Only the first wicket goes on the delivery record
                    if w_idx == 0:
                        delivery_record["wicket_kind"] = kind
                        delivery_record["wicket_player_out"] = player_out
                        delivery_record["wicket_player_out_id"] = registry.get(player_out)
                        delivery_record["wicket_fielders"] = fielders_str or None

                    # Update batter dismissal
                    if player_out in batter_stats:
                        ps = batter_stats[player_out]
                        if kind not in ("retired hurt",):
                            ps["not_out"] = False
                        ps["dismissal_kind"] = kind
                        # Bowler gets credit for caught and bowled too
                        if kind in BOWLER_WICKETS:
                            ps["dismissal_bowler_id"] = registry.get(bowler)
                        if fielders_json:
                            ps["dismissal_fielders"] = fielders_json

                        # Build dismissal text
                        ps["dismissal_text"] = _dismissal_text(
                            kind,
                            bowler,
                            fielders_str,
                            player_out,
                        )
                    elif player_out:
                        # Player not yet in batter_stats (e.g. non-striker run out)
                        batter_stats.setdefault(
                            player_out,
                            {
                                "runs": 0,
                                "balls_faced": 0,
                                "fours": 0,
                                "sixes": 0,
                                "not_out": kind == "retired hurt",
                                "dismissal_kind": kind,
                                "dismissal_bowler_id": registry.get(bowler) if kind in BOWLER_WICKETS else None,
                                "dismissal_fielders": fielders_json,
                                "dismissal_text": _dismissal_text(
                                    kind,
                                    bowler,
                                    fielders_str,
                                    player_out,
                                ),
                            },
                        )
                        if player_out not in batting_order:
                            batting_order.append(player_out)

                    # Count real wickets (not retired)
                    is_real_wicket = kind not in ("retired hurt", "retired out")
                    if is_real_wicket:
                        innings_wickets += 1
                        wicket_number += 1

                        # Bowler wicket
                        if kind in BOWLER_WICKETS:
                            bw["wickets"] += 1

                        # Fall of wicket
                        fow_record = {
                            "id": f"{innings_id}-fow-{wicket_number}",
                            "innings_id": innings_id,
                            "match_id": match_id,
                            "wicket_number": wicket_number,
                            "player_out_id": registry.get(player_out),
                            "runs_at_fall": innings_runs,
                            "overs_at_fall": _over_ball_display(over_num, ball_in_over),
                            "partnership_runs": partnership_runs,
                        }
                        all_fow.append(fow_record)

                        # Close current partnership
                        p1_id = registry.get(current_pair[0]) if len(current_pair) > 0 else None
                        p2_id = registry.get(current_pair[1]) if len(current_pair) > 1 else None
                        if p1_id and p2_id:
                            all_partnerships.append(
                                {
                                    "id": f"{innings_id}-part-{wicket_number}",
                                    "innings_id": innings_id,
                                    "match_id": match_id,
                                    "wicket_number": wicket_number,
                                    "batter1_id": p1_id,
                                    "batter2_id": p2_id,
                                    "runs": partnership_runs,
                                    "balls": partnership_balls,
                                    "is_unbroken": False,
                                }
                            )

                        # Reset partnership
                        partnership_runs = 0
                        partnership_balls = 0
                        current_pair = []

                # -- DRS review --
                review = del_obj.get("review")
                if review:
                    review_by = review.get("by", "")
                    review_decision = review.get("decision", "")
                    review_umpires_call = review.get("umpires_call", False)

                    # Normalize decision
                    if review_umpires_call:
                        normalized_result = "umpires_call"
                    elif review_decision in ("struck down", "overturned"):
                        normalized_result = "overturned"
                    else:
                        normalized_result = "upheld"

                    # Determine reviewing team
                    if review_by == "batting":
                        reviewing_team = batting_team
                    elif review_by == "fielding":
                        reviewing_team = bowling_team
                    else:
                        reviewing_team = review_by

                    # Derive review_type from wicket kind on this delivery.
                    # Cricsheet review.type is always "wicket" (a category flag),
                    # NOT the specific dismissal type. The actual dismissal type
                    # (lbw, caught, etc.) comes from the wicket on the delivery.
                    derived_review_type: str | None = None
                    if wickets:
                        derived_review_type = wickets[0].get("kind")

                    drs_id = f"{innings_id}-drs-{delivery_counter}"
                    all_drs.append(
                        {
                            "id": drs_id,
                            "match_id": match_id,
                            "innings_id": innings_id,
                            "over_number": _over_ball_display(over_num, ball_in_over),
                            "reviewing_team": reviewing_team,
                            "batter_id": registry.get(batter),
                            "bowler_id": registry.get(bowler),
                            "umpire": review.get("umpire"),
                            "original_decision": None,
                            "review_result": normalized_result,
                            "review_type": derived_review_type,
                        }
                    )

                    delivery_record["review_by"] = review_by
                    delivery_record["review_umpire"] = review.get("umpire")
                    delivery_record["review_batter"] = review.get("batter")
                    delivery_record["review_decision"] = review_decision
                    delivery_record["review_type"] = derived_review_type
                    delivery_record["review_umpires_call"] = review_umpires_call

                all_deliveries.append(delivery_record)

        # -- Close final partnership as unbroken --
        if current_pair and partnership_runs >= 0:
            p1_id = registry.get(current_pair[0]) if len(current_pair) > 0 else None
            p2_id = registry.get(current_pair[1]) if len(current_pair) > 1 else None
            if p1_id and p2_id:
                all_partnerships.append(
                    {
                        "id": f"{innings_id}-part-{wicket_number + 1}",
                        "innings_id": innings_id,
                        "match_id": match_id,
                        "wicket_number": wicket_number + 1,
                        "batter1_id": p1_id,
                        "batter2_id": p2_id,
                        "runs": partnership_runs,
                        "balls": partnership_balls,
                        "is_unbroken": True,
                    }
                )

        # -- Compute total overs --
        completed_overs = innings_balls // balls_per_over
        remaining_balls = innings_balls % balls_per_over
        total_overs = _format_overs(completed_overs, remaining_balls)

        # -- Innings record --
        innings_record = {
            "id": innings_id,
            "match_id": match_id,
            "innings_number": inns_num,
            "batting_team": batting_team,
            "bowling_team": bowling_team,
            "target_runs": target.get("runs"),
            "target_overs": target.get("overs"),
            "super_over": is_super_over,
            "declared": is_declared,
            "forfeited": is_forfeited,
            "total_runs": innings_runs,
            "total_wickets": innings_wickets,
            "total_overs": total_overs,
            "extras_total": extras_total,
            "extras_byes": extras_byes,
            "extras_legbyes": extras_legbyes,
            "extras_wides": extras_wides,
            "extras_noballs": extras_noballs,
            "extras_penalty": extras_penalty,
        }
        all_innings.append(innings_record)

        # -- Build batting scorecard --
        for order_idx, batter_name in enumerate(batting_order):
            bs = batter_stats[batter_name]
            player_id = registry.get(batter_name)
            if not player_id:
                continue
            sc_id = f"{innings_id}-bat-{player_id}"
            sr = (bs["runs"] / bs["balls_faced"] * 100) if bs["balls_faced"] > 0 else 0.0
            all_batting.append(
                {
                    "id": sc_id,
                    "innings_id": innings_id,
                    "match_id": match_id,
                    "player_id": player_id,
                    "batting_position": order_idx + 1,
                    "runs": bs["runs"],
                    "balls_faced": bs["balls_faced"],
                    "fours": bs["fours"],
                    "sixes": bs["sixes"],
                    "strike_rate": round(sr, 2),
                    "not_out": bs["not_out"],
                    "dismissal_kind": bs["dismissal_kind"],
                    "dismissal_bowler_id": bs.get("dismissal_bowler_id"),
                    "dismissal_fielders": bs.get("dismissal_fielders"),
                    "dismissal_text": bs.get("dismissal_text"),
                }
            )

            # -- Milestones for batters --
            runs = bs["runs"]
            milestone_type: str | None = None
            if 50 <= runs <= 99:
                milestone_type = "fifty"
            elif 100 <= runs <= 199:
                milestone_type = "century"
            elif 200 <= runs <= 299:
                milestone_type = "double_century"
            elif runs >= 300:
                milestone_type = "triple_century"

            if milestone_type:
                not_out_marker = "*" if bs["not_out"] else ""
                value = f"{runs}{not_out_marker} ({bs['balls_faced']})"
                all_milestones.append(
                    {
                        "id": f"{innings_id}-ms-{player_id}",
                        "match_id": match_id,
                        "innings_id": innings_id,
                        "player_id": player_id,
                        "milestone_type": milestone_type,
                        "value": value,
                        "career_count": None,  # requires cross-match aggregation
                    }
                )

        # -- Build bowling scorecard --
        for bowler_name, bw in bowler_stats.items():
            player_id = registry.get(bowler_name)
            if not player_id:
                continue
            sc_id = f"{innings_id}-bowl-{player_id}"
            total_balls = bw["balls"]
            comp_overs = total_balls // balls_per_over
            rem_balls = total_balls % balls_per_over
            overs_display = _format_overs(comp_overs, rem_balls)

            # Maidens: overs where bowler bowled a full over (balls_per_over legal
            # deliveries) and conceded 0 runs
            maidens = 0
            for _over_num, ov_stats in bowler_over_stats.get(bowler_name, {}).items():
                if ov_stats["legal_balls"] >= balls_per_over and ov_stats["runs"] == 0:
                    maidens += 1

            # Economy: runs per over
            total_overs_bowled = total_balls / balls_per_over if balls_per_over else 0
            economy = round(bw["runs_conceded"] / total_overs_bowled, 2) if total_overs_bowled > 0 else 0.0

            all_bowling.append(
                {
                    "id": sc_id,
                    "innings_id": innings_id,
                    "match_id": match_id,
                    "player_id": player_id,
                    "overs": overs_display,
                    "maidens": maidens,
                    "runs_conceded": bw["runs_conceded"],
                    "wickets": bw["wickets"],
                    "economy": economy,
                    "wides": bw["wides"],
                    "noballs": bw["noballs"],
                    "dot_balls": bw["dot_balls"],
                }
            )

            # -- Five-wicket haul milestone --
            if bw["wickets"] >= 5:
                all_milestones.append(
                    {
                        "id": f"{innings_id}-ms-5w-{player_id}",
                        "match_id": match_id,
                        "innings_id": innings_id,
                        "player_id": player_id,
                        "milestone_type": "five_wicket_haul",
                        "value": f"{bw['wickets']}/{bw['runs_conceded']}",
                        "career_count": None,
                    }
                )

    return {
        "match": match_record,
        "innings": all_innings,
        "deliveries": all_deliveries,
        "batting_scorecard": all_batting,
        "bowling_scorecard": all_bowling,
        "partnerships": all_partnerships,
        "fall_of_wickets": all_fow,
        "milestones": all_milestones,
        "drs_reviews": all_drs,
        "playing_xi": playing_xi_records,
        "match_officials": officials_records,
    }


def _other_team(team: str, teams: list[str]) -> str:
    """Return the opposing team name."""
    for t in teams:
        if t != team:
            return t
    return ""


def _dismissal_text(kind: str, bowler: str, fielders: str, player_out: str) -> str:
    """Build human-readable dismissal string."""
    match kind:
        case "bowled":
            return f"b {bowler}"
        case "caught":
            if fielders:
                return f"c {fielders} b {bowler}"
            return f"c & b {bowler}"
        case "caught and bowled":
            return f"c & b {bowler}"
        case "lbw":
            return f"lbw b {bowler}"
        case "run out":
            if fielders:
                return f"run out ({fielders})"
            return "run out"
        case "stumped":
            if fielders:
                return f"st {fielders} b {bowler}"
            return f"st b {bowler}"
        case "hit wicket":
            return f"hit wicket b {bowler}"
        case "retired hurt":
            return "retired hurt"
        case "retired out":
            return "retired out"
        case "handled the ball":
            return "handled the ball"
        case "obstructing the field":
            return "obstructing the field"
        case "timed out":
            return "timed out"
        case "hit the ball twice":
            return "hit the ball twice"
        case _:
            return kind


def parse_player_registry(csv_path: Path) -> list[dict[str, Any]]:
    """Parse Cricsheet people.csv into player dicts.

    The CSV columns include: identifier, name, unique_name, key_cricinfo,
    key_cricbuzz, and various other cross-reference keys.

    Note: people.csv does NOT contain batting_hand or bowling_style columns;
    those must be populated from an external enrichment source.
    """
    players: list[dict[str, Any]] = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            identifier = row.get("identifier", "").strip()
            if not identifier:
                continue
            name = row.get("name", row.get("unique_name", "")).strip()
            players.append(
                {
                    "id": identifier,
                    "name": name,
                    "batting_hand": None,  # not in Cricsheet people.csv
                    "bowling_style": None,  # not in Cricsheet people.csv
                    "playing_role": None,  # enrichment-only
                    "country": None,  # derived post-load from match appearances
                    "cricinfo_id": row.get("key_cricinfo", "").strip() or None,
                    "cricbuzz_id": row.get("key_cricbuzz", "").strip() or None,
                    "unique_name": row.get("unique_name", "").strip() or None,
                    "bowling_style_broad": None,  # derived during enrichment
                    "bowling_style_arm": None,  # derived during enrichment
                }
            )
    logger.info("Parsed %d players from registry", len(players))
    return players
