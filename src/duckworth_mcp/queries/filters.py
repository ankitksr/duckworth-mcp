"""Common match filter builder used across all tools.

Generates parameterized WHERE clauses from standard filter arguments.
Every tool that queries match-level data uses these filters for consistency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MatchFilters:
    """Standard filters accepted by most tools."""

    match_type: str | None = None
    gender: str | None = None
    team: str | None = None
    opposition: str | None = None
    venue: str | None = None
    city: str | None = None
    season: str | None = None
    event_name: str | None = None
    date_from: str | None = None
    date_to: str | None = None


@dataclass
class FilterResult:
    """SQL WHERE clause fragments and corresponding parameters."""

    clauses: list[str] = field(default_factory=list)
    params: list[Any] = field(default_factory=list)

    @property
    def where(self) -> str:
        if not self.clauses:
            return ""
        return "WHERE " + " AND ".join(self.clauses)

    @property
    def and_clause(self) -> str:
        """For appending to an existing WHERE."""
        if not self.clauses:
            return ""
        return "AND " + " AND ".join(self.clauses)

    def add(self, clause: str, param: Any) -> None:
        self.clauses.append(clause)
        self.params.append(param)


def build_match_filters(
    f: MatchFilters,
    *,
    match_alias: str = "m",
    delivery_alias: str | None = None,
) -> FilterResult:
    """Build parameterized WHERE clause from common match filters.

    Args:
        f: Filter values.
        match_alias: SQL alias for the matches table.
        delivery_alias: If set, also filter deliveries table directly.

    Returns:
        FilterResult with clauses and params lists.
    """
    result = FilterResult()
    m = match_alias

    if f.match_type:
        result.add(f"{m}.match_type = $1".replace("$1", "?"), f.match_type)
    if f.gender:
        result.add(f"{m}.gender = ?", f.gender)
    if f.team:
        result.add(
            f"({m}.team1 = ? OR {m}.team2 = ?)",
            f.team,
        )
        result.params.append(f.team)  # second placeholder
    if f.opposition:
        result.add(
            f"({m}.team1 = ? OR {m}.team2 = ?)",
            f.opposition,
        )
        result.params.append(f.opposition)
    if f.venue:
        result.add(f"{m}.venue ILIKE ?", f"%{f.venue}%")
    if f.city:
        result.add(f"{m}.city ILIKE ?", f"%{f.city}%")
    if f.season:
        result.add(f"{m}.season = ?", f.season)
    if f.event_name:
        result.add(f"{m}.event_name ILIKE ?", f"%{f.event_name}%")
    if f.date_from:
        result.add(f"{m}.start_date >= ?", f.date_from)
    if f.date_to:
        result.add(f"{m}.start_date <= ?", f.date_to)

    return result
