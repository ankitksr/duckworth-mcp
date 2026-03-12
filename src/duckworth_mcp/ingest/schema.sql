-- Cricket MCP DuckDB schema
-- Core tables mirror Cricsheet structure; derived tables add analytical depth.

--------------------------------------------------------------------
-- DIMENSION TABLES
--------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS players (
    id              VARCHAR PRIMARY KEY,   -- Cricsheet person key
    name            VARCHAR NOT NULL,
    batting_hand    VARCHAR,               -- 'Right hand bat', 'Left hand bat'
    bowling_style   VARCHAR,               -- 'Right arm fast', 'Legbreak', etc.
    playing_role    VARCHAR,               -- 'Batter', 'Bowler', 'Allrounder', 'Wicketkeeper Batter'
    country         VARCHAR
);

CREATE TABLE IF NOT EXISTS venues (
    id              INTEGER PRIMARY KEY,   -- auto-assigned
    name            VARCHAR NOT NULL,
    city            VARCHAR,
    country         VARCHAR,
    UNIQUE (name, city)
);

--------------------------------------------------------------------
-- CORE FACT TABLES (from Cricsheet JSON)
--------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS matches (
    id              VARCHAR PRIMARY KEY,   -- Cricsheet match ID
    match_type      VARCHAR NOT NULL,      -- Test, ODI, T20, MDM, ODM, IT20
    gender          VARCHAR NOT NULL,      -- male, female
    team1           VARCHAR NOT NULL,
    team2           VARCHAR NOT NULL,
    season          VARCHAR,
    start_date      DATE,
    end_date        DATE,
    venue           VARCHAR,
    city            VARCHAR,
    venue_id        INTEGER REFERENCES venues(id),
    event_name      VARCHAR,               -- tournament / series name
    event_match_number INTEGER,
    event_group     VARCHAR,
    balls_per_over  INTEGER DEFAULT 6,
    outcome_winner  VARCHAR,
    outcome_by_type VARCHAR,               -- runs, wickets, innings
    outcome_by_amount INTEGER,
    outcome_result  VARCHAR,               -- draw, tie, no result
    outcome_method  VARCHAR,               -- D/L, VJD, etc.
    toss_winner     VARCHAR,
    toss_decision   VARCHAR,               -- bat, field
    player_of_match VARCHAR,
    -- Series grouping (derived)
    series_id       VARCHAR
);

CREATE TABLE IF NOT EXISTS innings (
    id              VARCHAR PRIMARY KEY,   -- match_id || '-' || innings_number
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    innings_number  INTEGER NOT NULL,
    batting_team    VARCHAR NOT NULL,
    bowling_team    VARCHAR NOT NULL,
    target_runs     INTEGER,
    target_overs    DOUBLE,
    super_over      BOOLEAN DEFAULT FALSE,
    declared        BOOLEAN DEFAULT FALSE,
    forfeited       BOOLEAN DEFAULT FALSE,
    -- Aggregates (derived during load)
    total_runs      INTEGER,
    total_wickets   INTEGER,
    total_overs     DOUBLE,
    extras_total    INTEGER DEFAULT 0,
    extras_byes     INTEGER DEFAULT 0,
    extras_legbyes  INTEGER DEFAULT 0,
    extras_wides    INTEGER DEFAULT 0,
    extras_noballs  INTEGER DEFAULT 0,
    extras_penalty  INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS deliveries (
    id              BIGINT,                -- row number (auto-assigned during load)
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    over_number     INTEGER NOT NULL,
    ball_number     INTEGER NOT NULL,
    batter          VARCHAR NOT NULL,
    bowler          VARCHAR NOT NULL,
    non_striker     VARCHAR NOT NULL,
    runs_batter     INTEGER NOT NULL DEFAULT 0,
    runs_extras     INTEGER NOT NULL DEFAULT 0,
    runs_total      INTEGER NOT NULL DEFAULT 0,
    extras_type     VARCHAR,               -- wides, noballs, byes, legbyes, penalty
    extras_runs     INTEGER DEFAULT 0,
    wicket_kind     VARCHAR,               -- bowled, caught, lbw, run out, stumped, etc.
    wicket_player_out VARCHAR,
    wicket_fielders VARCHAR,               -- comma-separated
    -- DRS fields
    review_by       VARCHAR,
    review_umpire   VARCHAR,
    review_batter   VARCHAR,
    review_decision VARCHAR,
    review_type     VARCHAR,
    review_umpires_call BOOLEAN
);

--------------------------------------------------------------------
-- DERIVED TABLES (computed during ingestion)
--------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS series (
    id              VARCHAR PRIMARY KEY,   -- event_name || '|' || season || '|' || match_type
    event_name      VARCHAR NOT NULL,
    season          VARCHAR,
    match_type      VARCHAR,
    team1           VARCHAR,
    team2           VARCHAR,
    start_date      DATE,
    end_date        DATE,
    total_matches   INTEGER DEFAULT 0,
    total_runs      INTEGER DEFAULT 0,
    total_wickets   INTEGER DEFAULT 0,
    winner          VARCHAR,               -- series winner
    score_line      VARCHAR,               -- e.g. '2-1'
    significance    INTEGER DEFAULT 3      -- 1-5 scale
);

CREATE TABLE IF NOT EXISTS batting_scorecard (
    id              VARCHAR PRIMARY KEY,   -- innings_id || '-bat-' || player_id
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    player_id       VARCHAR NOT NULL REFERENCES players(id),
    batting_position INTEGER,
    runs            INTEGER NOT NULL DEFAULT 0,
    balls_faced     INTEGER NOT NULL DEFAULT 0,
    fours           INTEGER NOT NULL DEFAULT 0,
    sixes           INTEGER NOT NULL DEFAULT 0,
    strike_rate     DOUBLE,
    not_out         BOOLEAN DEFAULT FALSE,
    dismissal_kind  VARCHAR,
    dismissal_bowler VARCHAR,
    dismissal_fielder VARCHAR,
    dismissal_text  VARCHAR
);

CREATE TABLE IF NOT EXISTS bowling_scorecard (
    id              VARCHAR PRIMARY KEY,   -- innings_id || '-bowl-' || player_id
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    player_id       VARCHAR NOT NULL REFERENCES players(id),
    overs           DOUBLE NOT NULL DEFAULT 0,
    maidens         INTEGER NOT NULL DEFAULT 0,
    runs_conceded   INTEGER NOT NULL DEFAULT 0,
    wickets         INTEGER NOT NULL DEFAULT 0,
    economy         DOUBLE,
    wides           INTEGER DEFAULT 0,
    noballs         INTEGER DEFAULT 0,
    dot_balls       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS partnerships (
    id              VARCHAR PRIMARY KEY,
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    wicket_number   INTEGER NOT NULL,      -- 1st wicket, 2nd wicket, etc.
    batter1_id      VARCHAR NOT NULL REFERENCES players(id),
    batter2_id      VARCHAR NOT NULL REFERENCES players(id),
    runs            INTEGER NOT NULL DEFAULT 0,
    balls           INTEGER NOT NULL DEFAULT 0,
    is_unbroken     BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS fall_of_wickets (
    id              VARCHAR PRIMARY KEY,
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    wicket_number   INTEGER NOT NULL,
    player_out_id   VARCHAR REFERENCES players(id),
    runs_at_fall    INTEGER NOT NULL,
    overs_at_fall   DOUBLE NOT NULL,
    partnership_runs INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS milestones (
    id              VARCHAR PRIMARY KEY,
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    player_id       VARCHAR NOT NULL REFERENCES players(id),
    milestone_type  VARCHAR NOT NULL,      -- century, fifty, five_wicket_haul, etc.
    value           VARCHAR,               -- '147* (230)', '5/38'
    career_count    INTEGER                -- Nth century in career
);

CREATE TABLE IF NOT EXISTS eras (
    id              VARCHAR PRIMARY KEY,
    team            VARCHAR NOT NULL,
    era_type        VARCHAR NOT NULL,      -- captaincy, coaching
    match_type      VARCHAR,               -- NULL = all formats
    person_name     VARCHAR NOT NULL,
    start_date      DATE,
    end_date        DATE,
    start_series_id VARCHAR REFERENCES series(id),
    end_series_id   VARCHAR REFERENCES series(id)
);

CREATE TABLE IF NOT EXISTS drs_reviews (
    id              VARCHAR PRIMARY KEY,
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    innings_id      VARCHAR NOT NULL REFERENCES innings(id),
    over_number     DOUBLE NOT NULL,
    reviewing_team  VARCHAR NOT NULL,
    batter_id       VARCHAR REFERENCES players(id),
    bowler_id       VARCHAR REFERENCES players(id),
    umpire          VARCHAR,
    original_decision VARCHAR,
    review_result   VARCHAR NOT NULL,      -- upheld, overturned, umpires_call
    review_type     VARCHAR                -- lbw, caught, etc.
);

CREATE TABLE IF NOT EXISTS playing_xi (
    match_id        VARCHAR NOT NULL REFERENCES matches(id),
    team            VARCHAR NOT NULL,
    player_id       VARCHAR NOT NULL REFERENCES players(id),
    is_captain      BOOLEAN DEFAULT FALSE,
    is_keeper       BOOLEAN DEFAULT FALSE,
    batting_position INTEGER,
    PRIMARY KEY (match_id, player_id)
);

--------------------------------------------------------------------
-- INDEXES for analytical queries
--------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS idx_matches_type ON matches(match_type);
CREATE INDEX IF NOT EXISTS idx_matches_season ON matches(season);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(start_date);
CREATE INDEX IF NOT EXISTS idx_matches_teams ON matches(team1, team2);
CREATE INDEX IF NOT EXISTS idx_matches_event ON matches(event_name);
CREATE INDEX IF NOT EXISTS idx_matches_series ON matches(series_id);
CREATE INDEX IF NOT EXISTS idx_matches_venue ON matches(venue_id);

CREATE INDEX IF NOT EXISTS idx_innings_match ON innings(match_id);
CREATE INDEX IF NOT EXISTS idx_innings_team ON innings(batting_team);

CREATE INDEX IF NOT EXISTS idx_del_innings ON deliveries(innings_id);
CREATE INDEX IF NOT EXISTS idx_del_match ON deliveries(match_id);
CREATE INDEX IF NOT EXISTS idx_del_batter ON deliveries(batter);
CREATE INDEX IF NOT EXISTS idx_del_bowler ON deliveries(bowler);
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

CREATE INDEX IF NOT EXISTS idx_era_team ON eras(team);

CREATE INDEX IF NOT EXISTS idx_drs_match ON drs_reviews(match_id);

CREATE INDEX IF NOT EXISTS idx_xi_match ON playing_xi(match_id);
CREATE INDEX IF NOT EXISTS idx_xi_player ON playing_xi(player_id);
