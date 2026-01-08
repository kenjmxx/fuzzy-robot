"""Supabase client wrapper for HLTV Parser."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import structlog
from supabase import Client, create_client

from src.config import Settings, get_settings
from src.db.models import (
    Event,
    FailedMatch,
    Match,
    MatchParticipant,
    MatchPlayer,
    Player,
    ScrapingProgress,
    Team,
    TeamRanking,
)

logger = structlog.get_logger(__name__)


class SupabaseClient:
    """Wrapper for Supabase operations."""

    def __init__(self, settings: Optional[Settings] = None):
        """Initialize Supabase client.

        Args:
            settings: Application settings. Uses default if not provided.
        """
        self.settings = settings or get_settings()
        self._client: Optional[Client] = None
        self._failed_matches_log_path = Path("failed_matches.log")

    @property
    def client(self) -> Client:
        """Get or create Supabase client."""
        if self._client is None:
            self._client = create_client(
                self.settings.supabase_url,
                self.settings.supabase_key.get_secret_value(),
            )
        return self._client

    # ==================== Teams ====================

    async def upsert_team(self, team: Team) -> dict:
        """Upsert a team record.

        Args:
            team: Team model to upsert.

        Returns:
            Upserted record.
        """
        data = team.model_dump()
        data["scraped_at"] = data["scraped_at"].isoformat()

        result = (
            self.client.table("teams")
            .upsert(data, on_conflict="team_id")
            .execute()
        )

        logger.debug("team_upserted", team_id=team.team_id, team_name=team.team_name)
        return result.data[0] if result.data else {}

    async def upsert_teams_batch(self, teams: list[Team]) -> list[dict]:
        """Batch upsert teams.

        Args:
            teams: List of Team models.

        Returns:
            List of upserted records.
        """
        if not teams:
            return []

        data = []
        for team in teams:
            record = team.model_dump()
            record["scraped_at"] = record["scraped_at"].isoformat()
            data.append(record)

        result = (
            self.client.table("teams")
            .upsert(data, on_conflict="team_id")
            .execute()
        )

        logger.info("teams_batch_upserted", count=len(teams))
        return result.data

    async def get_team(self, team_id: int) -> Optional[dict]:
        """Get team by ID.

        Args:
            team_id: Team ID.

        Returns:
            Team record or None.
        """
        result = (
            self.client.table("teams")
            .select("*")
            .eq("team_id", team_id)
            .execute()
        )
        return result.data[0] if result.data else None

    async def get_all_teams(self) -> list[dict]:
        """Get all teams.

        Returns:
            List of team records.
        """
        result = self.client.table("teams").select("*").execute()
        return result.data

    # ==================== Players ====================

    async def upsert_player(self, player: Player) -> dict:
        """Upsert a player record.

        Args:
            player: Player model to upsert.

        Returns:
            Upserted record.
        """
        data = player.model_dump()

        result = (
            self.client.table("players")
            .upsert(data, on_conflict="player_id")
            .execute()
        )

        logger.debug(
            "player_upserted",
            player_id=player.player_id,
            player_name=player.player_name,
        )
        return result.data[0] if result.data else {}

    async def upsert_players_batch(self, players: list[Player]) -> list[dict]:
        """Batch upsert players.

        Args:
            players: List of Player models.

        Returns:
            List of upserted records.
        """
        if not players:
            return []

        data = [player.model_dump() for player in players]

        result = (
            self.client.table("players")
            .upsert(data, on_conflict="player_id")
            .execute()
        )

        logger.info("players_batch_upserted", count=len(players))
        return result.data

    # ==================== Events ====================

    async def upsert_event(self, event: Event) -> dict:
        """Upsert an event record.

        Args:
            event: Event model to upsert.

        Returns:
            Upserted record.
        """
        data = event.model_dump()
        if data.get("start_date"):
            data["start_date"] = data["start_date"].isoformat()
        if data.get("end_date"):
            data["end_date"] = data["end_date"].isoformat()

        result = (
            self.client.table("events")
            .upsert(data, on_conflict="event_id")
            .execute()
        )

        logger.debug("event_upserted", event_id=event.event_id, event_name=event.event_name)
        return result.data[0] if result.data else {}

    # ==================== Matches ====================

    async def upsert_match(self, match: Match) -> dict:
        """Upsert a match record.

        Args:
            match: Match model to upsert.

        Returns:
            Upserted record.
        """
        data = match.model_dump()
        data["date"] = data["date"].isoformat()
        data["scraped_at"] = data["scraped_at"].isoformat()

        # Convert JSONB fields properly
        if data.get("veto_data"):
            data["veto_data"] = json.dumps(data["veto_data"])
        if data.get("maps"):
            data["maps"] = json.dumps(data["maps"])

        result = (
            self.client.table("matches")
            .upsert(data, on_conflict="match_id")
            .execute()
        )

        logger.debug("match_upserted", match_id=match.match_id)
        return result.data[0] if result.data else {}

    async def upsert_matches_batch(self, matches: list[Match]) -> list[dict]:
        """Batch upsert matches.

        Args:
            matches: List of Match models.

        Returns:
            List of upserted records.
        """
        if not matches:
            return []

        data = []
        for match in matches:
            record = match.model_dump()
            record["date"] = record["date"].isoformat()
            record["scraped_at"] = record["scraped_at"].isoformat()
            if record.get("veto_data"):
                record["veto_data"] = json.dumps(record["veto_data"])
            if record.get("maps"):
                record["maps"] = json.dumps(record["maps"])
            data.append(record)

        result = (
            self.client.table("matches")
            .upsert(data, on_conflict="match_id")
            .execute()
        )

        logger.info("matches_batch_upserted", count=len(matches))
        return result.data

    async def get_match(self, match_id: int) -> Optional[dict]:
        """Get match by ID.

        Args:
            match_id: Match ID.

        Returns:
            Match record or None.
        """
        result = (
            self.client.table("matches")
            .select("*")
            .eq("match_id", match_id)
            .execute()
        )
        return result.data[0] if result.data else None

    async def match_exists(self, match_id: int) -> bool:
        """Check if match exists.

        Args:
            match_id: Match ID.

        Returns:
            True if match exists.
        """
        result = (
            self.client.table("matches")
            .select("match_id")
            .eq("match_id", match_id)
            .execute()
        )
        return len(result.data) > 0

    async def get_matches_without_details(self, limit: int = 100) -> list[dict]:
        """Get matches that need detail scraping.

        Args:
            limit: Maximum number of matches to return.

        Returns:
            List of match records without full details.
        """
        result = (
            self.client.table("matches")
            .select("match_id, date, team1_id, team2_id")
            .is_("veto_data", "null")
            .limit(limit)
            .execute()
        )
        return result.data

    # ==================== Match Participants ====================

    async def upsert_match_participants(
        self,
        participants: list[MatchParticipant],
    ) -> list[dict]:
        """Upsert match participants.

        Args:
            participants: List of MatchParticipant models.

        Returns:
            List of upserted records.
        """
        if not participants:
            return []

        data = [p.model_dump() for p in participants]
        for record in data:
            record["side"] = record["side"].value
            record["match_type"] = record["match_type"].value

        result = (
            self.client.table("match_participants")
            .upsert(data, on_conflict="match_id,team_id")
            .execute()
        )

        logger.debug("match_participants_upserted", count=len(participants))
        return result.data

    # ==================== Match Players ====================

    async def upsert_match_players(self, players: list[MatchPlayer]) -> list[dict]:
        """Upsert match players.

        Args:
            players: List of MatchPlayer models.

        Returns:
            List of upserted records.
        """
        if not players:
            return []

        data = [p.model_dump() for p in players]

        result = (
            self.client.table("match_players")
            .upsert(data, on_conflict="match_id,player_id")
            .execute()
        )

        logger.debug("match_players_upserted", count=len(players))
        return result.data

    # ==================== Team Rankings ====================

    async def upsert_team_ranking(self, ranking: TeamRanking) -> dict:
        """Upsert a team ranking record.

        Args:
            ranking: TeamRanking model to upsert.

        Returns:
            Upserted record.
        """
        data = ranking.model_dump()
        data["week_date"] = data["week_date"].strftime("%Y-%m-%d")
        data["scraped_at"] = data["scraped_at"].isoformat()

        result = (
            self.client.table("team_rankings")
            .upsert(data, on_conflict="week_date,team_id")
            .execute()
        )

        logger.debug(
            "team_ranking_upserted",
            week_date=ranking.week_date,
            team_id=ranking.team_id,
            rank=ranking.team_rank,
        )
        return result.data[0] if result.data else {}

    async def upsert_team_rankings_batch(
        self,
        rankings: list[TeamRanking],
    ) -> list[dict]:
        """Batch upsert team rankings.

        Args:
            rankings: List of TeamRanking models.

        Returns:
            List of upserted records.
        """
        if not rankings:
            return []

        data = []
        for ranking in rankings:
            record = ranking.model_dump()
            record["week_date"] = record["week_date"].strftime("%Y-%m-%d")
            record["scraped_at"] = record["scraped_at"].isoformat()
            data.append(record)

        result = (
            self.client.table("team_rankings")
            .upsert(data, on_conflict="week_date,team_id")
            .execute()
        )

        logger.info("team_rankings_batch_upserted", count=len(rankings))
        return result.data

    async def get_team_rank_at_date(
        self,
        team_id: int,
        date: datetime,
    ) -> Optional[int]:
        """Get team rank at a specific date.

        Args:
            team_id: Team ID.
            date: Date to check.

        Returns:
            Team rank or None if not ranked.
        """
        result = (
            self.client.table("team_rankings")
            .select("team_rank")
            .eq("team_id", team_id)
            .lte("week_date", date.strftime("%Y-%m-%d"))
            .order("week_date", desc=True)
            .limit(1)
            .execute()
        )
        return result.data[0]["team_rank"] if result.data else None

    async def get_ranking_weeks(self) -> list[str]:
        """Get all ranking week dates.

        Returns:
            List of week dates as strings.
        """
        result = (
            self.client.table("team_rankings")
            .select("week_date")
            .order("week_date", desc=True)
            .execute()
        )
        return list(set(r["week_date"] for r in result.data))

    # ==================== Scraping Progress ====================

    async def get_scraping_progress(self, team_id: int) -> Optional[dict]:
        """Get scraping progress for a team.

        Args:
            team_id: Team ID.

        Returns:
            Progress record or None.
        """
        result = (
            self.client.table("scraping_progress")
            .select("*")
            .eq("team_id", team_id)
            .execute()
        )
        return result.data[0] if result.data else None

    async def update_scraping_progress(self, progress: ScrapingProgress) -> dict:
        """Update scraping progress.

        Args:
            progress: ScrapingProgress model.

        Returns:
            Updated record.
        """
        data = progress.model_dump()
        if data.get("last_parsed_match_date"):
            data["last_parsed_match_date"] = data["last_parsed_match_date"].isoformat()
        data["updated_at"] = datetime.utcnow().isoformat()

        result = (
            self.client.table("scraping_progress")
            .upsert(data, on_conflict="team_id")
            .execute()
        )

        logger.debug(
            "scraping_progress_updated",
            team_id=progress.team_id,
            page=progress.current_page,
            processed=progress.matches_processed,
        )
        return result.data[0] if result.data else {}

    async def get_incomplete_teams(self) -> list[dict]:
        """Get teams with incomplete scraping.

        Returns:
            List of progress records for incomplete teams.
        """
        result = (
            self.client.table("scraping_progress")
            .select("*")
            .eq("completed", False)
            .execute()
        )
        return result.data

    # ==================== Failed Matches ====================

    async def log_failed_match(self, failed: FailedMatch) -> dict:
        """Log a failed match.

        Args:
            failed: FailedMatch model.

        Returns:
            Created record.
        """
        data = failed.model_dump()
        data["last_attempt_at"] = data["last_attempt_at"].isoformat()

        result = (
            self.client.table("failed_matches_log")
            .insert(data)
            .execute()
        )

        # Also log to local file
        self._log_failed_to_file(failed)

        logger.warning(
            "match_failed",
            match_id=failed.match_id,
            error_type=failed.error_type,
            retry_count=failed.retry_count,
        )
        return result.data[0] if result.data else {}

    def _log_failed_to_file(self, failed: FailedMatch) -> None:
        """Log failed match to local file.

        Args:
            failed: FailedMatch model.
        """
        with open(self._failed_matches_log_path, "a") as f:
            log_entry = {
                "timestamp": datetime.utcnow().isoformat(),
                "match_id": failed.match_id,
                "error_type": failed.error_type,
                "error_message": failed.error_message,
                "retry_count": failed.retry_count,
            }
            f.write(json.dumps(log_entry) + "\n")

    async def get_unresolved_failures(self) -> list[dict]:
        """Get unresolved failed matches.

        Returns:
            List of unresolved failure records.
        """
        result = (
            self.client.table("failed_matches_log")
            .select("*")
            .eq("resolved", False)
            .order("last_attempt_at", desc=True)
            .execute()
        )
        return result.data

    async def mark_failure_resolved(self, match_id: int) -> None:
        """Mark a failed match as resolved.

        Args:
            match_id: Match ID.
        """
        (
            self.client.table("failed_matches_log")
            .update({"resolved": True, "resolved_at": datetime.utcnow().isoformat()})
            .eq("match_id", match_id)
            .execute()
        )

    # ==================== Statistics ====================

    async def get_stats(self) -> dict[str, Any]:
        """Get scraping statistics.

        Returns:
            Dictionary with statistics.
        """
        result = self.client.table("scraping_stats").select("*").execute()
        return result.data[0] if result.data else {}

    async def get_match_count(self) -> int:
        """Get total match count.

        Returns:
            Number of matches.
        """
        result = (
            self.client.table("matches")
            .select("match_id", count="exact")
            .execute()
        )
        return result.count or 0

    async def get_matches_with_demo_count(self) -> int:
        """Get count of matches with demos.

        Returns:
            Number of matches with demos.
        """
        result = (
            self.client.table("matches")
            .select("match_id", count="exact")
            .eq("has_demo", True)
            .execute()
        )
        return result.count or 0
