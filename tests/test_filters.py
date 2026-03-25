"""Tests for the match filter builder."""

from __future__ import annotations

from duckworth_mcp.queries.filters import MatchFilters, build_match_filters


def test_empty_filters_return_empty_where():
    """No filters set -> empty WHERE clause."""
    result = build_match_filters(MatchFilters())
    assert result.where == ""
    assert result.and_clause == ""
    assert result.clauses == []
    assert result.params == []


def test_single_match_type_filter():
    """Setting match_type should produce a parameterized clause."""
    result = build_match_filters(MatchFilters(match_type="Test"))
    assert "m.match_type = ?" in result.where
    assert result.params == ["Test"]


def test_multiple_filters_joined_with_and():
    """Multiple filters should be AND-joined."""
    result = build_match_filters(MatchFilters(match_type="ODI", gender="male", season="2023/24"))
    assert result.where.count("AND") == 2
    assert len(result.params) == 3
    assert "ODI" in result.params
    assert "male" in result.params
    assert "2023/24" in result.params


def test_team_filter_generates_or_clause():
    """Team filter should check both team1 and team2."""
    result = build_match_filters(MatchFilters(team="India"))
    assert "team1 = ?" in result.where
    assert "team2 = ?" in result.where
    assert "OR" in result.where
    # Two params: one for team1, one for team2
    assert result.params.count("India") == 2


def test_venue_filter_uses_ilike():
    """Venue filter should use ILIKE for partial matching."""
    result = build_match_filters(MatchFilters(venue="Melbourne"))
    assert "ILIKE" in result.where
    assert "%Melbourne%" in result.params


def test_date_range_filters():
    """date_from and date_to should produce range clauses."""
    result = build_match_filters(MatchFilters(date_from="2020-01-01", date_to="2024-12-31"))
    assert ">=" in result.where
    assert "<=" in result.where
    assert "2020-01-01" in result.params
    assert "2024-12-31" in result.params


def test_custom_alias():
    """A custom match alias should be reflected in the clauses."""
    result = build_match_filters(MatchFilters(match_type="T20"), match_alias="mat")
    assert "mat.match_type = ?" in result.where


def test_and_clause_property():
    """and_clause should start with AND (for appending to existing WHERE)."""
    result = build_match_filters(MatchFilters(gender="female"))
    assert result.and_clause.startswith("AND ")
