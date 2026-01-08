"""Tests for database models."""

from datetime import datetime

import pytest

from src.db.models import (
    Event,
    Match,
    MatchParticipant,
    MatchPlayer,
    MatchType,
    ParticipantSide,
    Player,
    Team,
    TeamRanking,
)


class TestTeamModel:
    """Tests for Team model."""

    def test_create_team(self):
        """Test creating a team instance."""
        team = Team(
            team_id=4608,
            team_name="Natus Vincere",
            hltv_url="https://www.hltv.org/team/4608/natus-vincere",
        )

        assert team.team_id == 4608
        assert team.team_name == "Natus Vincere"
        assert "4608" in team.hltv_url

    def test_team_scraped_at_default(self):
        """Test that scraped_at has a default value."""
        team = Team(
            team_id=1,
            team_name="Test",
            hltv_url="https://example.com",
        )

        assert team.scraped_at is not None
        assert isinstance(team.scraped_at, datetime)


class TestPlayerModel:
    """Tests for Player model."""

    def test_create_player(self):
        """Test creating a player instance."""
        player = Player(
            player_id=7998,
            player_name="s1mple",
            nationality="UA",
            hltv_url="https://www.hltv.org/player/7998/s1mple",
            current_team_id=4608,
        )

        assert player.player_id == 7998
        assert player.player_name == "s1mple"
        assert player.nationality == "UA"

    def test_player_optional_fields(self):
        """Test player with optional fields as None."""
        player = Player(
            player_id=1,
            player_name="Test",
            hltv_url="https://example.com",
        )

        assert player.nationality is None
        assert player.current_team_id is None


class TestMatchModel:
    """Tests for Match model."""

    def test_create_match(self):
        """Test creating a match instance."""
        match = Match(
            match_id=2371234,
            date=datetime(2025, 6, 15, 14, 0, 0),
            event_id=7148,
            is_lan=True,
            has_demo=True,
            demo_url="https://example.com/demo.dem",
            team1_id=4608,
            team2_id=6667,
            team1_score=2,
            team2_score=1,
            format="bo3",
        )

        assert match.match_id == 2371234
        assert match.is_lan is True
        assert match.has_demo is True
        assert match.format == "bo3"

    def test_match_with_veto_data(self):
        """Test match with veto data."""
        veto = [
            {"order": 1, "team_name": "NAVI", "action": "ban", "map_name": "Vertigo"},
            {"order": 2, "team_name": "FaZe", "action": "ban", "map_name": "Ancient"},
        ]

        match = Match(
            match_id=1,
            date=datetime.now(),
            veto_data=veto,
        )

        assert match.veto_data is not None
        assert len(match.veto_data) == 2
        assert match.veto_data[0]["action"] == "ban"

    def test_match_with_maps(self):
        """Test match with map results."""
        maps = [
            {
                "map_name": "Mirage",
                "map_order": 1,
                "team1_score": 16,
                "team2_score": 13,
            },
            {
                "map_name": "Inferno",
                "map_order": 2,
                "team1_score": 12,
                "team2_score": 16,
            },
        ]

        match = Match(
            match_id=1,
            date=datetime.now(),
            maps=maps,
        )

        assert match.maps is not None
        assert len(match.maps) == 2


class TestMatchParticipantModel:
    """Tests for MatchParticipant model."""

    def test_create_participant(self):
        """Test creating a match participant."""
        participant = MatchParticipant(
            match_id=1,
            team_id=4608,
            side=ParticipantSide.TEAM1,
            team_rank_at_match=1,
            match_type=MatchType.TOP50_VS_TOP50,
        )

        assert participant.side == ParticipantSide.TEAM1
        assert participant.match_type == MatchType.TOP50_VS_TOP50
        assert participant.team_rank_at_match == 1

    def test_match_type_values(self):
        """Test match type enum values."""
        assert MatchType.TOP50_VS_TOP50.value == "Top50_vs_Top50"
        assert MatchType.TOP50_VS_OTHER.value == "Top50_vs_Other"


class TestMatchPlayerModel:
    """Tests for MatchPlayer model."""

    def test_create_match_player(self):
        """Test creating a match player."""
        player = MatchPlayer(
            match_id=1,
            team_id=4608,
            player_id=7998,
            is_standin=False,
        )

        assert player.is_standin is False

    def test_standin_player(self):
        """Test marking player as stand-in."""
        player = MatchPlayer(
            match_id=1,
            team_id=4608,
            player_id=9999,
            is_standin=True,
        )

        assert player.is_standin is True


class TestTeamRankingModel:
    """Tests for TeamRanking model."""

    def test_create_ranking(self):
        """Test creating a team ranking."""
        ranking = TeamRanking(
            week_date=datetime(2025, 6, 9),  # Monday
            team_id=4608,
            team_rank=1,
        )

        assert ranking.team_rank == 1
        assert ranking.team_id == 4608

    def test_ranking_date_format(self):
        """Test ranking date."""
        ranking = TeamRanking(
            week_date=datetime(2025, 1, 6),
            team_id=1,
            team_rank=50,
        )

        assert ranking.week_date.year == 2025


class TestEventModel:
    """Tests for Event model."""

    def test_create_event(self):
        """Test creating an event."""
        event = Event(
            event_id=7148,
            event_name="IEM Cologne 2025",
            category="S-Tier",
            is_lan=True,
            location="Cologne, Germany",
            start_date=datetime(2025, 7, 15),
            end_date=datetime(2025, 7, 27),
        )

        assert event.event_name == "IEM Cologne 2025"
        assert event.is_lan is True
        assert event.category == "S-Tier"
