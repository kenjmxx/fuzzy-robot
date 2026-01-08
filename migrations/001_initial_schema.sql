-- HLTV Parser Database Schema
-- Migration 001: Initial schema

-- Enable UUID extension if needed
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Teams table
CREATE TABLE IF NOT EXISTS teams (
    team_id INTEGER PRIMARY KEY,
    team_name TEXT NOT NULL,
    hltv_url TEXT NOT NULL,
    scraped_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_teams_name ON teams(team_name);

-- Players table
CREATE TABLE IF NOT EXISTS players (
    player_id INTEGER PRIMARY KEY,
    player_name TEXT NOT NULL,
    nationality TEXT,
    hltv_url TEXT NOT NULL,
    current_team_id INTEGER REFERENCES teams(team_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_players_name ON players(player_name);
CREATE INDEX IF NOT EXISTS idx_players_team ON players(current_team_id);

-- Events table
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY,
    event_name TEXT NOT NULL,
    category TEXT,
    is_lan BOOLEAN DEFAULT FALSE,
    location TEXT,
    start_date TIMESTAMPTZ,
    end_date TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_events_name ON events(event_name);
CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);
CREATE INDEX IF NOT EXISTS idx_events_dates ON events(start_date, end_date);

-- Matches table
CREATE TABLE IF NOT EXISTS matches (
    match_id INTEGER PRIMARY KEY,
    date TIMESTAMPTZ NOT NULL,
    event_id INTEGER REFERENCES events(event_id) ON DELETE SET NULL,
    is_lan BOOLEAN DEFAULT FALSE,
    demo_url TEXT,
    has_demo BOOLEAN DEFAULT FALSE,
    veto_data JSONB,
    maps JSONB,
    patch_version TEXT,
    team1_id INTEGER REFERENCES teams(team_id),
    team2_id INTEGER REFERENCES teams(team_id),
    team1_score INTEGER,
    team2_score INTEGER,
    format TEXT,
    scraped_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(date);
CREATE INDEX IF NOT EXISTS idx_matches_event ON matches(event_id);
CREATE INDEX IF NOT EXISTS idx_matches_teams ON matches(team1_id, team2_id);
CREATE INDEX IF NOT EXISTS idx_matches_has_demo ON matches(has_demo) WHERE has_demo = TRUE;

-- GIN indexes for JSONB columns
CREATE INDEX IF NOT EXISTS idx_matches_veto_data ON matches USING GIN (veto_data);
CREATE INDEX IF NOT EXISTS idx_matches_maps ON matches USING GIN (maps);

-- Match participants table
CREATE TABLE IF NOT EXISTS match_participants (
    id SERIAL PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    side TEXT NOT NULL CHECK (side IN ('team1', 'team2')),
    team_rank_at_match INTEGER,
    match_type TEXT NOT NULL CHECK (match_type IN ('Top50_vs_Top50', 'Top50_vs_Other')),
    UNIQUE(match_id, team_id)
);

CREATE INDEX IF NOT EXISTS idx_match_participants_match ON match_participants(match_id);
CREATE INDEX IF NOT EXISTS idx_match_participants_team ON match_participants(team_id);
CREATE INDEX IF NOT EXISTS idx_match_participants_type ON match_participants(match_type);

-- Match players table
CREATE TABLE IF NOT EXISTS match_players (
    id SERIAL PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
    is_standin BOOLEAN DEFAULT FALSE,
    UNIQUE(match_id, player_id)
);

CREATE INDEX IF NOT EXISTS idx_match_players_match ON match_players(match_id);
CREATE INDEX IF NOT EXISTS idx_match_players_team ON match_players(team_id);
CREATE INDEX IF NOT EXISTS idx_match_players_player ON match_players(player_id);

-- Team rankings table (weekly)
CREATE TABLE IF NOT EXISTS team_rankings (
    id SERIAL PRIMARY KEY,
    week_date DATE NOT NULL,
    team_id INTEGER NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    team_rank INTEGER NOT NULL CHECK (team_rank >= 1 AND team_rank <= 100),
    scraped_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(week_date, team_id)
);

CREATE INDEX IF NOT EXISTS idx_team_rankings_week ON team_rankings(week_date);
CREATE INDEX IF NOT EXISTS idx_team_rankings_team ON team_rankings(team_id);
CREATE INDEX IF NOT EXISTS idx_team_rankings_rank ON team_rankings(team_rank);

-- Failed matches log table
CREATE TABLE IF NOT EXISTS failed_matches_log (
    id SERIAL PRIMARY KEY,
    match_id INTEGER NOT NULL,
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    retry_count INTEGER DEFAULT 0,
    last_attempt_at TIMESTAMPTZ DEFAULT NOW(),
    resolved BOOLEAN DEFAULT FALSE,
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_failed_matches_match ON failed_matches_log(match_id);
CREATE INDEX IF NOT EXISTS idx_failed_matches_resolved ON failed_matches_log(resolved) WHERE resolved = FALSE;

-- Scraping progress table (for resumable operations)
CREATE TABLE IF NOT EXISTS scraping_progress (
    team_id INTEGER PRIMARY KEY REFERENCES teams(team_id) ON DELETE CASCADE,
    current_page INTEGER DEFAULT 1,
    last_parsed_match_date TIMESTAMPTZ,
    total_matches_found INTEGER DEFAULT 0,
    matches_processed INTEGER DEFAULT 0,
    completed BOOLEAN DEFAULT FALSE,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Function to get team rank at a specific date
CREATE OR REPLACE FUNCTION get_team_rank_at_date(p_team_id INTEGER, p_date DATE)
RETURNS INTEGER AS $$
DECLARE
    v_rank INTEGER;
BEGIN
    SELECT team_rank INTO v_rank
    FROM team_rankings
    WHERE team_id = p_team_id
      AND week_date <= p_date
    ORDER BY week_date DESC
    LIMIT 1;

    RETURN v_rank;
END;
$$ LANGUAGE plpgsql;

-- Function to check if team was in Top 50 at date
CREATE OR REPLACE FUNCTION is_top50_at_date(p_team_id INTEGER, p_date DATE)
RETURNS BOOLEAN AS $$
DECLARE
    v_rank INTEGER;
BEGIN
    v_rank := get_team_rank_at_date(p_team_id, p_date);
    RETURN v_rank IS NOT NULL AND v_rank <= 50;
END;
$$ LANGUAGE plpgsql;

-- Function to determine match type
CREATE OR REPLACE FUNCTION determine_match_type(p_team1_id INTEGER, p_team2_id INTEGER, p_date DATE)
RETURNS TEXT AS $$
DECLARE
    v_team1_top50 BOOLEAN;
    v_team2_top50 BOOLEAN;
BEGIN
    v_team1_top50 := is_top50_at_date(p_team1_id, p_date);
    v_team2_top50 := is_top50_at_date(p_team2_id, p_date);

    IF v_team1_top50 AND v_team2_top50 THEN
        RETURN 'Top50_vs_Top50';
    ELSE
        RETURN 'Top50_vs_Other';
    END IF;
END;
$$ LANGUAGE plpgsql;

-- Trigger to update scraped_at on matches update
CREATE OR REPLACE FUNCTION update_scraped_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.scraped_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER matches_update_scraped_at
    BEFORE UPDATE ON matches
    FOR EACH ROW
    EXECUTE FUNCTION update_scraped_at();

-- Trigger to update scraping_progress.updated_at
CREATE TRIGGER scraping_progress_update_timestamp
    BEFORE UPDATE ON scraping_progress
    FOR EACH ROW
    EXECUTE FUNCTION update_scraped_at();

-- View for matches with team names and ranks
CREATE OR REPLACE VIEW matches_enriched AS
SELECT
    m.*,
    t1.team_name AS team1_name,
    t2.team_name AS team2_name,
    e.event_name,
    e.category AS event_category,
    get_team_rank_at_date(m.team1_id, m.date::date) AS team1_rank_at_match,
    get_team_rank_at_date(m.team2_id, m.date::date) AS team2_rank_at_match,
    determine_match_type(m.team1_id, m.team2_id, m.date::date) AS match_type
FROM matches m
LEFT JOIN teams t1 ON m.team1_id = t1.team_id
LEFT JOIN teams t2 ON m.team2_id = t2.team_id
LEFT JOIN events e ON m.event_id = e.event_id;

-- Statistics view
CREATE OR REPLACE VIEW scraping_stats AS
SELECT
    (SELECT COUNT(*) FROM teams) AS total_teams,
    (SELECT COUNT(*) FROM matches) AS total_matches,
    (SELECT COUNT(*) FROM matches WHERE has_demo = TRUE) AS matches_with_demo,
    (SELECT COUNT(*) FROM events) AS total_events,
    (SELECT COUNT(*) FROM players) AS total_players,
    (SELECT COUNT(DISTINCT week_date) FROM team_rankings) AS ranking_weeks,
    (SELECT COUNT(*) FROM failed_matches_log WHERE resolved = FALSE) AS unresolved_failures,
    (SELECT COUNT(*) FROM scraping_progress WHERE completed = FALSE) AS teams_in_progress;
