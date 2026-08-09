-- Indexes for analytical queries.
-- Created AFTER bulk data loading for much faster ingestion.

CREATE INDEX IF NOT EXISTS idx_matches_type ON matches(match_type);
CREATE INDEX IF NOT EXISTS idx_matches_season ON matches(season);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(start_date);
CREATE INDEX IF NOT EXISTS idx_matches_teams ON matches(team1, team2);
CREATE INDEX IF NOT EXISTS idx_matches_event ON matches(event_name);
CREATE INDEX IF NOT EXISTS idx_matches_series ON matches(series_id);
CREATE INDEX IF NOT EXISTS idx_matches_venue ON matches(venue_id);
CREATE INDEX IF NOT EXISTS idx_matches_potm_id ON matches(player_of_match_id);

CREATE INDEX IF NOT EXISTS idx_innings_match ON innings(match_id);
CREATE INDEX IF NOT EXISTS idx_innings_team ON innings(batting_team);

CREATE INDEX IF NOT EXISTS idx_del_innings ON deliveries(innings_id);
CREATE INDEX IF NOT EXISTS idx_del_match ON deliveries(match_id);
CREATE INDEX IF NOT EXISTS idx_del_batter ON deliveries(batter);
CREATE INDEX IF NOT EXISTS idx_del_batter_id ON deliveries(batter_id);
CREATE INDEX IF NOT EXISTS idx_del_bowler ON deliveries(bowler);
CREATE INDEX IF NOT EXISTS idx_del_bowler_id ON deliveries(bowler_id);
CREATE INDEX IF NOT EXISTS idx_del_over ON deliveries(over_number);

CREATE INDEX IF NOT EXISTS idx_bat_sc_player ON batting_scorecard(player_id);
CREATE INDEX IF NOT EXISTS idx_bat_sc_match ON batting_scorecard(match_id);
CREATE INDEX IF NOT EXISTS idx_bat_sc_innings ON batting_scorecard(innings_id);

CREATE INDEX IF NOT EXISTS idx_bowl_sc_player ON bowling_scorecard(player_id);
CREATE INDEX IF NOT EXISTS idx_bowl_sc_match ON bowling_scorecard(match_id);

CREATE INDEX IF NOT EXISTS idx_partnership_innings ON partnerships(innings_id);
CREATE INDEX IF NOT EXISTS idx_partnership_match ON partnerships(match_id);

CREATE INDEX IF NOT EXISTS idx_fow_innings ON fall_of_wickets(innings_id);

CREATE INDEX IF NOT EXISTS idx_milestone_match ON milestones(match_id);
CREATE INDEX IF NOT EXISTS idx_milestone_player ON milestones(player_id);
CREATE INDEX IF NOT EXISTS idx_milestone_type ON milestones(milestone_type);

CREATE INDEX IF NOT EXISTS idx_drs_match ON drs_reviews(match_id);

CREATE INDEX IF NOT EXISTS idx_xi_match ON playing_xi(match_id);
CREATE INDEX IF NOT EXISTS idx_xi_player ON playing_xi(player_id);

CREATE INDEX IF NOT EXISTS idx_officials_match ON match_officials(match_id);
CREATE INDEX IF NOT EXISTS idx_bat_sc_dismissal_bowler ON batting_scorecard(dismissal_bowler_id);
CREATE INDEX IF NOT EXISTS idx_players_cricinfo ON players(cricinfo_id);
CREATE INDEX IF NOT EXISTS idx_players_cricbuzz ON players(cricbuzz_id);
