"""Rankings scraper for HLTV Top-50 teams."""

import re
from datetime import datetime, timedelta
from typing import Optional

import structlog

from src.db.models import Team, TeamRanking
from src.scrapers.base import BaseScraper, ParseError

logger = structlog.get_logger(__name__)


class RankingsScraper(BaseScraper):
    """Scraper for HLTV team rankings."""

    # CSS selectors for rankings page
    RANKING_TABLE_SELECTOR = ".ranking"
    RANKED_TEAM_SELECTOR = ".ranked-team"
    TEAM_NAME_SELECTOR = ".name"
    TEAM_LOGO_SELECTOR = ".team-logo"
    RANK_SELECTOR = ".position"

    def _get_monday_dates_for_year(self, year: int) -> list[datetime]:
        """Get all Monday dates for a given year.

        Args:
            year: Target year.

        Returns:
            List of Monday dates.
        """
        mondays = []
        # Start from first day of year
        date = datetime(year, 1, 1)

        # Find first Monday
        while date.weekday() != 0:
            date += timedelta(days=1)

        # Collect all Mondays in year
        while date.year == year:
            mondays.append(date)
            date += timedelta(days=7)

        return mondays

    def _build_ranking_url(self, date: datetime) -> str:
        """Build URL for rankings page on specific date.

        Args:
            date: Date for rankings.

        Returns:
            Rankings page URL.
        """
        # HLTV uses format: /ranking/teams/YYYY/month/day
        date_path = date.strftime("%Y/%B/%d").lower()
        return self.build_url(f"/ranking/teams/{date_path}")

    async def scrape_ranking_week(
        self,
        week_date: datetime,
        top_n: int = 50,
    ) -> tuple[list[Team], list[TeamRanking]]:
        """Scrape rankings for a specific week.

        Args:
            week_date: Monday of the week to scrape.
            top_n: Number of top teams to scrape (default 50).

        Returns:
            Tuple of (teams, rankings) lists.
        """
        url = self._build_ranking_url(week_date)
        logger.info("scraping_ranking", week_date=week_date.isoformat(), url=url)

        soup = await self.fetch_page(url)

        # Find ranking container
        ranked_teams = soup.select(self.RANKED_TEAM_SELECTOR)

        if not ranked_teams:
            logger.warning("no_ranked_teams_found", url=url)
            raise ParseError(f"No ranked teams found at {url}")

        teams = []
        rankings = []

        for i, team_elem in enumerate(ranked_teams[:top_n], 1):
            try:
                team, ranking = self._parse_ranked_team(team_elem, i, week_date)
                teams.append(team)
                rankings.append(ranking)
                self._metrics["items_parsed"] += 1
            except Exception as e:
                logger.error(
                    "parse_ranked_team_failed",
                    rank=i,
                    error=str(e),
                )
                self._metrics["errors"] += 1

        logger.info(
            "ranking_week_scraped",
            week_date=week_date.isoformat(),
            teams_count=len(teams),
        )

        return teams, rankings

    def _parse_ranked_team(
        self,
        elem,
        expected_rank: int,
        week_date: datetime,
    ) -> tuple[Team, TeamRanking]:
        """Parse a single ranked team element.

        Args:
            elem: BeautifulSoup element for ranked team.
            expected_rank: Expected rank position.
            week_date: Week date for ranking.

        Returns:
            Tuple of (Team, TeamRanking).
        """
        # Extract rank
        rank_elem = elem.select_one(self.RANK_SELECTOR)
        rank_text = self.safe_get_text(rank_elem, str(expected_rank))
        rank = int(re.sub(r"[^\d]", "", rank_text) or expected_rank)

        # Extract team info
        team_link = elem.select_one("a.moreLink")
        if not team_link:
            team_link = elem.select_one("a[href*='/team/']")

        if not team_link:
            raise ParseError(f"No team link found for rank {rank}")

        team_url = self.safe_get_attr(team_link, "href")
        team_id = self.extract_id_from_url(team_url)

        if team_id is None:
            raise ParseError(f"Could not extract team ID from {team_url}")

        # Extract team name
        name_elem = elem.select_one(self.TEAM_NAME_SELECTOR)
        team_name = self.safe_get_text(name_elem, f"Team_{team_id}")

        team = Team(
            team_id=team_id,
            team_name=team_name,
            hltv_url=self.build_url(team_url),
        )

        ranking = TeamRanking(
            week_date=week_date,
            team_id=team_id,
            team_rank=rank,
        )

        return team, ranking

    async def scrape_all_rankings_for_year(
        self,
        year: Optional[int] = None,
        top_n: int = 50,
    ) -> tuple[list[Team], list[TeamRanking]]:
        """Scrape all weekly rankings for a year.

        Args:
            year: Target year (defaults to settings.target_year).
            top_n: Number of top teams per week.

        Returns:
            Tuple of (all_teams, all_rankings).
        """
        year = year or self.settings.target_year
        self.start_metrics()

        mondays = self._get_monday_dates_for_year(year)
        logger.info(
            "scraping_year_rankings",
            year=year,
            weeks=len(mondays),
            top_n=top_n,
        )

        all_teams: dict[int, Team] = {}  # Deduplicate by team_id
        all_rankings: list[TeamRanking] = []

        for monday in mondays:
            try:
                teams, rankings = await self.scrape_ranking_week(monday, top_n)

                # Deduplicate teams
                for team in teams:
                    if team.team_id not in all_teams:
                        all_teams[team.team_id] = team
                    else:
                        # Update with latest info
                        all_teams[team.team_id] = team

                all_rankings.extend(rankings)

                # Save to database periodically
                await self.db.upsert_teams_batch(list(all_teams.values()))
                await self.db.upsert_team_rankings_batch(rankings)

            except Exception as e:
                logger.error(
                    "ranking_week_failed",
                    week_date=monday.isoformat(),
                    error=str(e),
                )
                self._metrics["errors"] += 1

        metrics = self.get_metrics()
        logger.info(
            "year_rankings_complete",
            year=year,
            total_teams=len(all_teams),
            total_rankings=len(all_rankings),
            metrics=metrics,
        )

        return list(all_teams.values()), all_rankings

    async def get_unique_top50_team_ids(
        self,
        year: Optional[int] = None,
    ) -> set[int]:
        """Get all unique team IDs that were in Top-50 during the year.

        Args:
            year: Target year.

        Returns:
            Set of unique team IDs.
        """
        year = year or self.settings.target_year
        teams, _ = await self.scrape_all_rankings_for_year(year)
        return {team.team_id for team in teams}

    async def scrape(
        self,
        year: Optional[int] = None,
        top_n: int = 50,
    ) -> tuple[list[Team], list[TeamRanking]]:
        """Main scrape method.

        Args:
            year: Target year.
            top_n: Number of top teams per week.

        Returns:
            Tuple of (teams, rankings).
        """
        return await self.scrape_all_rankings_for_year(year, top_n)
