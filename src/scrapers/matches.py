"""Match details scraper for individual match pages."""

import re
from datetime import datetime
from typing import Any, Optional

import structlog

from src.db.models import (
    Event,
    FailedMatch,
    Match,
    MatchParticipant,
    MatchPlayer,
    MatchType,
    ParticipantSide,
    Player,
)
from src.scrapers.base import BaseScraper, ParseError

logger = structlog.get_logger(__name__)


class MatchScraper(BaseScraper):
    """Scraper for individual match detail pages."""

    # CSS selectors for match page elements
    MATCH_INFO_BOX_SELECTOR = ".match-info-box, .teamsBox"
    TEAM_BOX_SELECTOR = ".team1-gradient, .team2-gradient, .team"
    TEAM_NAME_SELECTOR = ".teamName"
    TEAM_LOGO_SELECTOR = ".logo"
    PLAYER_SELECTOR = ".player"
    STANDIN_INDICATOR = "stand-in"

    # Veto selectors
    VETO_BOX_SELECTOR = ".veto-box"
    VETO_ROW_SELECTOR = ".padding"

    # Map results selectors
    MAPS_HOLDER_SELECTOR = ".mapholder, .maps"
    MAP_NAME_SELECTOR = ".mapname"
    MAP_SCORE_SELECTOR = ".results-team-score"

    # Event selectors
    EVENT_SELECTOR = ".event a, .timeAndEvent a[href*='/events/']"
    EVENT_NAME_SELECTOR = ".eventName, .event-name"

    # Demo selectors
    DEMO_SELECTOR = "a[href*='.dem'], a[href*='gotv'], .stream-box a[href*='demo']"

    # Date selector
    DATE_SELECTOR = ".date, .timeAndEvent .date, [data-unix]"

    def _build_match_url(self, match_id: int) -> str:
        """Build URL for match page.

        Args:
            match_id: Match ID.

        Returns:
            Match page URL.
        """
        return self.build_url(f"/matches/{match_id}/_")

    async def scrape_match_details(self, match_id: int) -> Optional[Match]:
        """Scrape full details for a single match.

        Args:
            match_id: Match ID to scrape.

        Returns:
            Match model with full details or None on failure.
        """
        url = self._build_match_url(match_id)
        logger.info("scraping_match", match_id=match_id, url=url)

        try:
            soup = await self.fetch_page(url)

            # Parse all match details
            match_data = self._parse_match_page(soup, match_id)

            if not match_data:
                raise ParseError(f"Failed to parse match {match_id}")

            # Create Match model
            match = Match(
                match_id=match_id,
                date=match_data["date"],
                event_id=match_data.get("event_id"),
                is_lan=match_data.get("is_lan", False),
                demo_url=match_data.get("demo_url"),
                has_demo=match_data.get("has_demo", False),
                veto_data=match_data.get("veto_data"),
                maps=match_data.get("maps"),
                patch_version=match_data.get("patch_version"),
                team1_id=match_data.get("team1_id"),
                team2_id=match_data.get("team2_id"),
                team1_score=match_data.get("team1_score"),
                team2_score=match_data.get("team2_score"),
                format=match_data.get("format"),
            )

            # Upsert match to database
            await self.db.upsert_match(match)

            # Save event if present
            if match_data.get("event"):
                await self.db.upsert_event(match_data["event"])

            # Save players
            if match_data.get("players"):
                await self.db.upsert_players_batch(match_data["players"])

            # Save match players
            if match_data.get("match_players"):
                await self.db.upsert_match_players(match_data["match_players"])

            # Save match participants
            if match_data.get("match_participants"):
                await self.db.upsert_match_participants(match_data["match_participants"])

            self._metrics["items_parsed"] += 1

            logger.info(
                "match_scraped",
                match_id=match_id,
                team1_id=match.team1_id,
                team2_id=match.team2_id,
                has_demo=match.has_demo,
            )

            return match

        except Exception as e:
            self._metrics["errors"] += 1
            logger.error(
                "match_scrape_failed",
                match_id=match_id,
                error=str(e),
            )

            # Log failure
            failed = FailedMatch(
                match_id=match_id,
                error_type=type(e).__name__,
                error_message=str(e),
            )
            await self.db.log_failed_match(failed)

            return None

    def _parse_match_page(
        self,
        soup,
        match_id: int,
    ) -> Optional[dict[str, Any]]:
        """Parse match page content.

        Args:
            soup: BeautifulSoup parsed HTML.
            match_id: Match ID.

        Returns:
            Dictionary with match data.
        """
        result: dict[str, Any] = {"match_id": match_id}

        # Parse date
        result["date"] = self._parse_match_date(soup)

        # Parse teams
        team1_data, team2_data = self._parse_teams(soup)
        result["team1_id"] = team1_data.get("team_id")
        result["team2_id"] = team2_data.get("team_id")
        result["team1_score"] = team1_data.get("score", 0)
        result["team2_score"] = team2_data.get("score", 0)

        # Collect players
        all_players = []
        match_players = []

        for player_data in team1_data.get("players", []):
            player = Player(
                player_id=player_data["player_id"],
                player_name=player_data["player_name"],
                nationality=player_data.get("nationality"),
                hltv_url=player_data["hltv_url"],
                current_team_id=result["team1_id"],
            )
            all_players.append(player)

            match_player = MatchPlayer(
                match_id=match_id,
                team_id=result["team1_id"],
                player_id=player_data["player_id"],
                is_standin=player_data.get("is_standin", False),
            )
            match_players.append(match_player)

        for player_data in team2_data.get("players", []):
            player = Player(
                player_id=player_data["player_id"],
                player_name=player_data["player_name"],
                nationality=player_data.get("nationality"),
                hltv_url=player_data["hltv_url"],
                current_team_id=result["team2_id"],
            )
            all_players.append(player)

            match_player = MatchPlayer(
                match_id=match_id,
                team_id=result["team2_id"],
                player_id=player_data["player_id"],
                is_standin=player_data.get("is_standin", False),
            )
            match_players.append(match_player)

        result["players"] = all_players
        result["match_players"] = match_players

        # Parse event
        event_data = self._parse_event(soup)
        if event_data:
            result["event_id"] = event_data.get("event_id")
            result["is_lan"] = event_data.get("is_lan", False)
            result["event"] = Event(
                event_id=event_data["event_id"],
                event_name=event_data["event_name"],
                category=event_data.get("category"),
                is_lan=event_data.get("is_lan", False),
            )

        # Parse veto
        result["veto_data"] = self._parse_veto(soup)

        # Parse maps
        maps_data = self._parse_maps(soup)
        result["maps"] = maps_data
        result["format"] = self._determine_format(maps_data)

        # Parse demo
        demo_data = self._parse_demo(soup)
        result["demo_url"] = demo_data.get("url")
        result["has_demo"] = demo_data.get("has_demo", False)

        # Parse patch version (if available)
        result["patch_version"] = self._parse_patch_version(soup)

        # Create match participants
        if result.get("team1_id") and result.get("team2_id"):
            result["match_participants"] = self._create_match_participants(
                match_id,
                result["team1_id"],
                result["team2_id"],
                result.get("date"),
            )

        return result

    def _parse_match_date(self, soup) -> datetime:
        """Parse match date from page.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Match datetime.
        """
        # Try data-unix attribute first
        date_elem = soup.select_one("[data-unix]")
        if date_elem:
            unix_ts = self.safe_get_attr(date_elem, "data-unix")
            if unix_ts:
                try:
                    return datetime.fromtimestamp(int(unix_ts) / 1000)
                except (ValueError, OSError):
                    pass

        # Fallback to text parsing
        date_elem = soup.select_one(self.DATE_SELECTOR)
        if date_elem:
            date_text = self.safe_get_text(date_elem)
            parsed = self.parse_date(date_text)
            if parsed:
                return parsed

        logger.warning("could_not_parse_match_date")
        return datetime.utcnow()

    def _parse_teams(self, soup) -> tuple[dict, dict]:
        """Parse team information from match page.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Tuple of (team1_data, team2_data).
        """
        team1_data: dict[str, Any] = {"players": []}
        team2_data: dict[str, Any] = {"players": []}

        # Find team boxes
        team1_box = soup.select_one(".team1-gradient, .team-left")
        team2_box = soup.select_one(".team2-gradient, .team-right")

        if team1_box:
            team1_data = self._parse_team_box(team1_box)
        if team2_box:
            team2_data = self._parse_team_box(team2_box)

        # Parse scores from central score display
        score_elem = soup.select_one(".score, .team1-gradient .won, .team2-gradient .won")
        if score_elem:
            scores = re.findall(r"\d+", self.safe_get_text(score_elem))
            if len(scores) >= 2:
                team1_data["score"] = int(scores[0])
                team2_data["score"] = int(scores[1])

        return team1_data, team2_data

    def _parse_team_box(self, team_box) -> dict[str, Any]:
        """Parse team box element.

        Args:
            team_box: BeautifulSoup element for team box.

        Returns:
            Team data dictionary.
        """
        result: dict[str, Any] = {"players": []}

        # Get team link and ID
        team_link = team_box.select_one("a[href*='/team/']")
        if team_link:
            team_url = self.safe_get_attr(team_link, "href")
            result["team_id"] = self.extract_id_from_url(team_url)
            result["team_name"] = self.safe_get_text(
                team_link.select_one(".teamName, .team-name")
            ) or self.safe_get_text(team_link)
            result["team_url"] = self.build_url(team_url)

        # Get score
        score_elem = team_box.select_one(".won, .lost, .score")
        if score_elem:
            score_text = self.safe_get_text(score_elem)
            scores = re.findall(r"\d+", score_text)
            if scores:
                result["score"] = int(scores[0])

        # Parse players
        player_elems = team_box.select(".player, .player-holder, tr.player")
        for player_elem in player_elems:
            player_data = self._parse_player(player_elem)
            if player_data:
                result["players"].append(player_data)

        return result

    def _parse_player(self, player_elem) -> Optional[dict[str, Any]]:
        """Parse player element.

        Args:
            player_elem: BeautifulSoup element for player.

        Returns:
            Player data dictionary or None.
        """
        player_link = player_elem.select_one("a[href*='/player/']")
        if not player_link:
            return None

        player_url = self.safe_get_attr(player_link, "href")
        player_id = self.extract_id_from_url(player_url, r"/player/(\d+)/")

        if player_id is None:
            return None

        player_name = self.safe_get_text(
            player_link.select_one(".name, .player-nick")
        ) or self.safe_get_text(player_link)

        # Check for stand-in indicator
        is_standin = False
        standin_indicator = player_elem.select_one(".player-note, .standin")
        if standin_indicator:
            is_standin = self.STANDIN_INDICATOR in self.safe_get_text(
                standin_indicator
            ).lower()

        # Also check class names
        elem_classes = self.safe_get_attr(player_elem, "class", "").lower()
        if self.STANDIN_INDICATOR in elem_classes:
            is_standin = True

        # Get nationality from flag
        flag_elem = player_elem.select_one(".flag, img[src*='flag']")
        nationality = None
        if flag_elem:
            flag_src = self.safe_get_attr(flag_elem, "src")
            flag_match = re.search(r"/(\w+)\.gif", flag_src)
            if flag_match:
                nationality = flag_match.group(1).upper()

        return {
            "player_id": player_id,
            "player_name": player_name,
            "hltv_url": self.build_url(player_url),
            "is_standin": is_standin,
            "nationality": nationality,
        }

    def _parse_event(self, soup) -> Optional[dict[str, Any]]:
        """Parse event information.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Event data dictionary or None.
        """
        event_link = soup.select_one(self.EVENT_SELECTOR)
        if not event_link:
            return None

        event_url = self.safe_get_attr(event_link, "href")
        event_id = self.extract_id_from_url(event_url, r"/events/(\d+)/")

        if event_id is None:
            return None

        event_name = self.safe_get_text(
            event_link.select_one(self.EVENT_NAME_SELECTOR)
        ) or self.safe_get_text(event_link)

        # Check for LAN indicator
        is_lan = False
        event_box = soup.select_one(".event, .timeAndEvent")
        if event_box:
            box_text = self.safe_get_text(event_box).lower()
            is_lan = "lan" in box_text

        # Try to determine category from event name or classes
        category = self._categorize_event(event_name, soup)

        return {
            "event_id": event_id,
            "event_name": event_name,
            "is_lan": is_lan,
            "category": category,
        }

    def _categorize_event(self, event_name: str, soup) -> Optional[str]:
        """Categorize event based on name and page content.

        Args:
            event_name: Event name.
            soup: BeautifulSoup parsed HTML.

        Returns:
            Event category or None.
        """
        name_lower = event_name.lower()

        if "major" in name_lower:
            return "Major"
        if "blast" in name_lower or "esl pro league" in name_lower:
            return "S-Tier"
        if "iem" in name_lower:
            return "S-Tier"

        # Could add more sophisticated categorization
        return None

    def _parse_veto(self, soup) -> Optional[list[dict[str, Any]]]:
        """Parse veto sequence.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            List of veto actions or None.
        """
        veto_box = soup.select_one(self.VETO_BOX_SELECTOR)
        if not veto_box:
            return None

        veto_actions = []
        veto_rows = veto_box.select(self.VETO_ROW_SELECTOR)

        for i, row in enumerate(veto_rows, 1):
            text = self.safe_get_text(row).lower()

            # Parse veto action
            action_data = self._parse_veto_line(text, i)
            if action_data:
                veto_actions.append(action_data)

        return veto_actions if veto_actions else None

    def _parse_veto_line(
        self,
        text: str,
        order: int,
    ) -> Optional[dict[str, Any]]:
        """Parse a single veto line.

        Args:
            text: Veto line text.
            order: Order in sequence.

        Returns:
            Veto action dictionary or None.
        """
        # Pattern: "1. TeamName removed/picked MapName"
        patterns = [
            (r"(\w+)\s+removed\s+(\w+)", "ban"),
            (r"(\w+)\s+picked\s+(\w+)", "pick"),
            (r"(\w+)\s+was\s+left\s+over", "decider"),
        ]

        for pattern, action_type in patterns:
            match = re.search(pattern, text)
            if match:
                return {
                    "order": order,
                    "team_name": match.group(1),
                    "action": action_type,
                    "map_name": match.group(2) if action_type != "decider" else match.group(1),
                }

        return None

    def _parse_maps(self, soup) -> Optional[list[dict[str, Any]]]:
        """Parse map results.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            List of map results or None.
        """
        maps_holder = soup.select_one(self.MAPS_HOLDER_SELECTOR)
        if not maps_holder:
            return None

        maps = []
        map_holders = maps_holder.select(".mapholder, .map")

        for i, map_elem in enumerate(map_holders, 1):
            map_data = self._parse_map(map_elem, i)
            if map_data:
                maps.append(map_data)

        return maps if maps else None

    def _parse_map(self, map_elem, order: int) -> Optional[dict[str, Any]]:
        """Parse single map result.

        Args:
            map_elem: BeautifulSoup element for map.
            order: Map order in series.

        Returns:
            Map result dictionary or None.
        """
        # Get map name
        map_name_elem = map_elem.select_one(self.MAP_NAME_SELECTOR)
        map_name = self.safe_get_text(map_name_elem, "Unknown")

        # Skip if not a real map
        if map_name.lower() in ["tba", "default", "unknown", ""]:
            return None

        # Get scores
        score_elems = map_elem.select(self.MAP_SCORE_SELECTOR)
        team1_score = 0
        team2_score = 0

        if len(score_elems) >= 2:
            team1_score = int(re.sub(r"\D", "", self.safe_get_text(score_elems[0])) or 0)
            team2_score = int(re.sub(r"\D", "", self.safe_get_text(score_elems[1])) or 0)

        result = {
            "map_name": map_name,
            "map_order": order,
            "team1_score": team1_score,
            "team2_score": team2_score,
        }

        # Try to get half scores if available
        half_scores = map_elem.select(".results-half-score, .ct-half, .t-half")
        if len(half_scores) >= 4:
            result["team1_ct_score"] = int(
                re.sub(r"\D", "", self.safe_get_text(half_scores[0])) or 0
            )
            result["team1_t_score"] = int(
                re.sub(r"\D", "", self.safe_get_text(half_scores[1])) or 0
            )
            result["team2_ct_score"] = int(
                re.sub(r"\D", "", self.safe_get_text(half_scores[2])) or 0
            )
            result["team2_t_score"] = int(
                re.sub(r"\D", "", self.safe_get_text(half_scores[3])) or 0
            )

        return result

    def _determine_format(
        self,
        maps: Optional[list[dict[str, Any]]],
    ) -> Optional[str]:
        """Determine match format from maps.

        Args:
            maps: List of map results.

        Returns:
            Format string (bo1, bo3, bo5) or None.
        """
        if not maps:
            return None

        map_count = len(maps)
        if map_count == 1:
            return "bo1"
        elif map_count in [2, 3]:
            return "bo3"
        elif map_count in [4, 5]:
            return "bo5"
        return None

    def _parse_demo(self, soup) -> dict[str, Any]:
        """Parse demo download information.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Demo data dictionary.
        """
        demo_link = soup.select_one(self.DEMO_SELECTOR)
        if demo_link:
            demo_url = self.safe_get_attr(demo_link, "href")
            if demo_url:
                return {
                    "url": demo_url if demo_url.startswith("http") else self.build_url(demo_url),
                    "has_demo": True,
                }

        return {"url": None, "has_demo": False}

    def _parse_patch_version(self, soup) -> Optional[str]:
        """Parse game patch version if available.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Patch version string or None.
        """
        # HLTV doesn't always show patch version
        # Look for it in various locations
        version_patterns = [
            r"patch\s+([\d.]+)",
            r"version\s+([\d.]+)",
            r"update\s+([\d.]+)",
        ]

        page_text = soup.get_text().lower()

        for pattern in version_patterns:
            match = re.search(pattern, page_text)
            if match:
                return match.group(1)

        return None

    async def _create_match_participants(
        self,
        match_id: int,
        team1_id: int,
        team2_id: int,
        match_date: Optional[datetime],
    ) -> list[MatchParticipant]:
        """Create match participant records.

        Args:
            match_id: Match ID.
            team1_id: Team 1 ID.
            team2_id: Team 2 ID.
            match_date: Match date for rank lookup.

        Returns:
            List of MatchParticipant models.
        """
        participants = []

        # Get ranks at match date
        team1_rank = None
        team2_rank = None

        if match_date:
            team1_rank = await self.db.get_team_rank_at_date(team1_id, match_date)
            team2_rank = await self.db.get_team_rank_at_date(team2_id, match_date)

        # Determine match type
        team1_top50 = team1_rank is not None and team1_rank <= 50
        team2_top50 = team2_rank is not None and team2_rank <= 50

        if team1_top50 and team2_top50:
            match_type = MatchType.TOP50_VS_TOP50
        else:
            match_type = MatchType.TOP50_VS_OTHER

        participants.append(
            MatchParticipant(
                match_id=match_id,
                team_id=team1_id,
                side=ParticipantSide.TEAM1,
                team_rank_at_match=team1_rank,
                match_type=match_type,
            )
        )

        participants.append(
            MatchParticipant(
                match_id=match_id,
                team_id=team2_id,
                side=ParticipantSide.TEAM2,
                team_rank_at_match=team2_rank,
                match_type=match_type,
            )
        )

        return participants

    async def scrape(self, match_id: int) -> Optional[Match]:
        """Main scrape method.

        Args:
            match_id: Match ID to scrape.

        Returns:
            Match model or None.
        """
        return await self.scrape_match_details(match_id)

    async def scrape_batch(
        self,
        match_ids: list[int],
        batch_size: int = 100,
    ) -> list[Match]:
        """Scrape multiple matches.

        Args:
            match_ids: List of match IDs.
            batch_size: Batch size for database operations.

        Returns:
            List of successfully scraped matches.
        """
        self.start_metrics()
        matches = []

        logger.info(
            "scraping_match_batch",
            total=len(match_ids),
            batch_size=batch_size,
        )

        for i, match_id in enumerate(match_ids, 1):
            # Check if already exists with full details
            existing = await self.db.get_match(match_id)
            if existing and existing.get("veto_data"):
                logger.debug("match_already_scraped", match_id=match_id)
                continue

            match = await self.scrape_match_details(match_id)
            if match:
                matches.append(match)

            if i % batch_size == 0:
                logger.info(
                    "batch_progress",
                    processed=i,
                    total=len(match_ids),
                    success=len(matches),
                )

        metrics = self.get_metrics()
        logger.info(
            "match_batch_complete",
            total=len(match_ids),
            success=len(matches),
            metrics=metrics,
        )

        return matches
