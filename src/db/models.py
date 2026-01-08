"""Pydantic models for database entities."""

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class MatchType(str, Enum):
    """Match type classification."""

    TOP50_VS_TOP50 = "Top50_vs_Top50"
    TOP50_VS_OTHER = "Top50_vs_Other"


class ParticipantSide(str, Enum):
    """Team side in a match."""

    TEAM1 = "team1"
    TEAM2 = "team2"


class Team(BaseModel):
    """Team entity."""

    team_id: int = Field(..., description="HLTV team ID")
    team_name: str = Field(..., description="Team name")
    hltv_url: str = Field(..., description="HLTV team page URL")
    scraped_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Timestamp of last scrape",
    )


class Player(BaseModel):
    """Player entity."""

    player_id: int = Field(..., description="HLTV player ID")
    player_name: str = Field(..., description="Player nickname")
    nationality: Optional[str] = Field(None, description="Player nationality")
    hltv_url: str = Field(..., description="HLTV player page URL")
    current_team_id: Optional[int] = Field(None, description="Current team ID")


class Event(BaseModel):
    """Event/Tournament entity."""

    event_id: int = Field(..., description="HLTV event ID")
    event_name: str = Field(..., description="Event name")
    category: Optional[str] = Field(
        None,
        description="Event category (Major, S-Tier, etc.)",
    )
    is_lan: bool = Field(default=False, description="Whether event is LAN")
    location: Optional[str] = Field(None, description="Event location")
    start_date: Optional[datetime] = Field(None, description="Event start date")
    end_date: Optional[datetime] = Field(None, description="Event end date")


class VetoAction(BaseModel):
    """Single veto action."""

    order: int = Field(..., description="Veto order (1, 2, 3...)")
    team_id: int = Field(..., description="Team that performed the action")
    action: str = Field(..., description="Action type: 'ban', 'pick', 'decider'")
    map_name: str = Field(..., description="Map name")


class MapResult(BaseModel):
    """Single map result."""

    map_name: str = Field(..., description="Map name")
    map_order: int = Field(..., description="Map order in series")
    team1_score: int = Field(..., description="Team 1 score")
    team2_score: int = Field(..., description="Team 2 score")
    team1_ct_score: Optional[int] = Field(None, description="Team 1 CT side score")
    team1_t_score: Optional[int] = Field(None, description="Team 1 T side score")
    team2_ct_score: Optional[int] = Field(None, description="Team 2 CT side score")
    team2_t_score: Optional[int] = Field(None, description="Team 2 T side score")
    overtime_scores: Optional[list[dict[str, int]]] = Field(
        None,
        description="Overtime scores if applicable",
    )


class Match(BaseModel):
    """Match entity."""

    match_id: int = Field(..., description="HLTV match ID (primary key)")
    date: datetime = Field(..., description="Match date and time")
    event_id: Optional[int] = Field(None, description="Event ID (FK)")
    is_lan: bool = Field(default=False, description="Whether match is LAN")
    demo_url: Optional[str] = Field(None, description="Demo download URL")
    has_demo: bool = Field(default=False, description="Whether demo is available")
    veto_data: Optional[list[dict[str, Any]]] = Field(
        None,
        description="Veto sequence as JSONB",
    )
    maps: Optional[list[dict[str, Any]]] = Field(
        None,
        description="Map results as JSONB",
    )
    patch_version: Optional[str] = Field(None, description="Game patch version")
    scraped_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Timestamp of last scrape",
    )

    # Additional metadata
    team1_id: Optional[int] = Field(None, description="Team 1 ID")
    team2_id: Optional[int] = Field(None, description="Team 2 ID")
    team1_score: Optional[int] = Field(None, description="Team 1 final score")
    team2_score: Optional[int] = Field(None, description="Team 2 final score")
    format: Optional[str] = Field(None, description="Match format (bo1, bo3, bo5)")


class MatchParticipant(BaseModel):
    """Match participant (team) entity."""

    match_id: int = Field(..., description="Match ID (FK)")
    team_id: int = Field(..., description="Team ID (FK)")
    side: ParticipantSide = Field(..., description="Team side (team1/team2)")
    team_rank_at_match: Optional[int] = Field(
        None,
        description="Team rank at match date",
    )
    match_type: MatchType = Field(..., description="Match type classification")


class MatchPlayer(BaseModel):
    """Match player entity."""

    match_id: int = Field(..., description="Match ID (FK)")
    team_id: int = Field(..., description="Team ID (FK)")
    player_id: int = Field(..., description="Player ID (FK)")
    is_standin: bool = Field(default=False, description="Whether player is stand-in")


class TeamRanking(BaseModel):
    """Weekly team ranking entity."""

    week_date: datetime = Field(..., description="Week date (Monday)")
    team_id: int = Field(..., description="Team ID (FK)")
    team_rank: int = Field(..., description="Team rank (1-50)")
    scraped_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Timestamp of scrape",
    )


class FailedMatch(BaseModel):
    """Failed match log entry."""

    match_id: int = Field(..., description="Match ID that failed")
    error_type: str = Field(..., description="Error type/category")
    error_message: str = Field(..., description="Error message")
    retry_count: int = Field(default=0, description="Number of retry attempts")
    last_attempt_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last retry attempt timestamp",
    )


class ScrapingProgress(BaseModel):
    """Scraping progress tracker for resumable operations."""

    team_id: int = Field(..., description="Team ID being scraped")
    current_page: int = Field(default=1, description="Current page number")
    last_parsed_match_date: Optional[datetime] = Field(
        None,
        description="Last parsed match date",
    )
    total_matches_found: int = Field(default=0, description="Total matches found")
    matches_processed: int = Field(default=0, description="Matches processed count")
    completed: bool = Field(default=False, description="Whether scraping is complete")
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last update timestamp",
    )
