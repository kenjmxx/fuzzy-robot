"""Results page scraper for team match history."""

import re
from datetime import datetime
from typing import Any, Optional

import structlog

from src.db.models import Match, ScrapingProgress
from src.scrapers.base import BaseScraper, ParseError

logger = structlog.get_logger(__name__)


class ResultsScraper(BaseScraper):
    """Scraper for team results pages."""

    # CSS selectors - targeting main results container only
    RESULTS_CONTAINER_SELECTOR = ".results-holder"
    RESULTS_SUBLIST_SELECTOR = ".results-sublist"
    RESULT_CON_SELECTOR = ".result-con"
    DATE_HEADLINE_SELECTOR = ".standard-headline"

    # Pagination
    PAGINATION_SELECTOR = ".pagination-nav"
    NEXT_PAGE_SELECTOR = 'a[href*="offset="]'

    def _build_results_url(self, team_id: int, offset: int = 0) -> str:
        """Build URL for team results page.

        Args:
            team_id: Team ID.
            offset: Page offset (0, 100, 200, etc.)

        Returns:
            Results page URL.
        """
        base_path = f"/results?team={team_id}"
        # Filter by date range for 2025
        start_date = f"{self.settings.target_year}-01-01"
        end_date = f"{self.settings.target_year}-12-31"
        date_filter = f"&startDate={start_date}&endDate={end_date}"

        if offset > 0:
            return self.build_url(f"{base_path}{date_filter}&offset={offset}")
        return self.build_url(f"{base_path}{date_filter}")

    def _extract_match_count_from_header(self, soup) -> Optional[int]:
        """Extract total match count from page header.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Total match count or None.
        """
        # Look for text like "Results (123)"
        header = soup.select_one(".results-holder-header, .contentHeaderBox")
        if header:
            text = self.safe_get_text(header)
            match = re.search(r"\((\d+)\)", text)
            if match:
                return int(match.group(1))
        return None

    def _has_next_page(self, soup) -> tuple[bool, Optional[int]]:
        """Check if there's a next page.

        Args:
            soup: BeautifulSoup parsed HTML.

        Returns:
            Tuple of (has_next, next_offset).
        """
        pagination = soup.select_one(self.PAGINATION_SELECTOR)
        if not pagination:
            return False, None

        # Find next page link
        next_links = pagination.select(self.NEXT_PAGE_SELECTOR)
        for link in next_links:
            href = self.safe_get_attr(link, "href")
            if "offset=" in href:
                match = re.search(r"offset=(\d+)", href)
                if match:
                    return True, int(match.group(1))

        return False, None

    async def scrape_team_results(
        self,
        team_id: int,
        resume_from_page: int = 1,
        max_pages: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Scrape all results for a team.

        Args:
            team_id: Team ID to scrape.
            resume_from_page: Page to resume from (1-based).
            max_pages: Maximum pages to scrape (None for all).

        Returns:
            List of match info dictionaries.
        """
        self.start_metrics()
        all_matches = []
        offset = (resume_from_page - 1) * 100
        page_num = resume_from_page
        expected_total: Optional[int] = None

        logger.info(
            "scraping_team_results",
            team_id=team_id,
            start_page=resume_from_page,
        )

        while True:
            if max_pages and page_num > max_pages:
                break

            url = self._build_results_url(team_id, offset)
            logger.debug("fetching_results_page", team_id=team_id, page=page_num, url=url)

            try:
                soup = await self.fetch_page(url)

                # Get expected total on first page
                if expected_total is None:
                    expected_total = self._extract_match_count_from_header(soup)
                    logger.info(
                        "expected_match_count",
                        team_id=team_id,
                        expected=expected_total,
                    )

                # Parse results from main container only
                page_matches = self._parse_results_page(soup, team_id)

                if not page_matches:
                    logger.info(
                        "no_more_results",
                        team_id=team_id,
                        page=page_num,
                    )
                    break

                # Check if matches are within target year
                valid_matches = []
                for match_info in page_matches:
                    if match_info.get("date"):
                        match_date = match_info["date"]
                        if self.is_within_date_range(match_date):
                            valid_matches.append(match_info)
                        elif match_date.year < self.settings.target_year:
                            # Passed target year boundary
                            logger.info(
                                "reached_year_boundary",
                                team_id=team_id,
                                last_date=match_date.isoformat(),
                            )
                            all_matches.extend(valid_matches)
                            return all_matches

                all_matches.extend(valid_matches)

                # Update progress
                progress = ScrapingProgress(
                    team_id=team_id,
                    current_page=page_num,
                    last_parsed_match_date=valid_matches[-1]["date"] if valid_matches else None,
                    matches_processed=len(all_matches),
                )
                await self.db.update_scraping_progress(progress)

                # Check for next page
                has_next, next_offset = self._has_next_page(soup)
                if not has_next:
                    break

                offset = next_offset or offset + 100
                page_num += 1

            except Exception as e:
                logger.error(
                    "results_page_failed",
                    team_id=team_id,
                    page=page_num,
                    error=str(e),
                )
                self._metrics["errors"] += 1
                raise

        # Verify count
        if expected_total and len(all_matches) != expected_total:
            logger.warning(
                "match_count_mismatch",
                team_id=team_id,
                expected=expected_total,
                actual=len(all_matches),
            )

        # Mark as completed
        progress = ScrapingProgress(
            team_id=team_id,
            current_page=page_num,
            total_matches_found=expected_total or len(all_matches),
            matches_processed=len(all_matches),
            completed=True,
        )
        await self.db.update_scraping_progress(progress)

        logger.info(
            "team_results_complete",
            team_id=team_id,
            total_matches=len(all_matches),
            pages_scraped=page_num,
        )

        return all_matches

    def _parse_results_page(self, soup, team_id: int) -> list[dict[str, Any]]:
        """Parse results from a single page.

        Args:
            soup: BeautifulSoup parsed HTML.
            team_id: Team ID for context.

        Returns:
            List of match info dictionaries.
        """
        matches = []

        # Get main results container only (ignore sidebars)
        results_holder = soup.select_one(self.RESULTS_CONTAINER_SELECTOR)
        if not results_holder:
            logger.warning("no_results_container", team_id=team_id)
            return matches

        # Parse each date section
        date_sections = results_holder.select(self.RESULTS_SUBLIST_SELECTOR)

        current_date: Optional[datetime] = None

        for section in date_sections:
            # Get date headline
            date_elem = section.select_one(self.DATE_HEADLINE_SELECTOR)
            if date_elem:
                date_text = self.safe_get_text(date_elem)
                parsed_date = self._parse_results_date(date_text)
                if parsed_date:
                    current_date = parsed_date

            # Parse result items
            result_items = section.select(self.RESULT_CON_SELECTOR)
            for item in result_items:
                try:
                    match_info = self._parse_result_item(item, current_date, team_id)
                    if match_info:
                        matches.append(match_info)
                        self._metrics["items_parsed"] += 1
                except Exception as e:
                    logger.error(
                        "parse_result_item_failed",
                        team_id=team_id,
                        error=str(e),
                    )
                    self._metrics["errors"] += 1

        return matches

    def _parse_results_date(self, date_text: str) -> Optional[datetime]:
        """Parse date from results page header.

        Args:
            date_text: Date text like "Results for December 15th 2025"

        Returns:
            Parsed datetime or None.
        """
        # Remove "Results for " prefix
        date_text = re.sub(r"Results\s+for\s+", "", date_text, flags=re.IGNORECASE)
        # Remove ordinal suffixes (1st, 2nd, 3rd, etc.)
        date_text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", date_text)

        return self.parse_date(date_text)

    def _parse_result_item(
        self,
        item,
        current_date: Optional[datetime],
        team_id: int,
    ) -> Optional[dict[str, Any]]:
        """Parse a single result item.

        Args:
            item: BeautifulSoup element for result.
            current_date: Current date context.
            team_id: Team ID for context.

        Returns:
            Match info dictionary or None.
        """
        # Get match link
        match_link = item.select_one("a.a-reset")
        if not match_link:
            return None

        match_url = self.safe_get_attr(match_link, "href")
        match_id = self.extract_id_from_url(match_url, r"/matches/(\d+)/")

        if match_id is None:
            logger.warning("no_match_id", url=match_url)
            return None

        # Get teams
        team_cells = item.select(".team-cell, .team")
        team1_name = ""
        team2_name = ""
        team1_id: Optional[int] = None
        team2_id: Optional[int] = None

        if len(team_cells) >= 2:
            team1_link = team_cells[0].select_one("a[href*='/team/']")
            team2_link = team_cells[1].select_one("a[href*='/team/']")

            if team1_link:
                team1_name = self.safe_get_text(team1_link)
                team1_id = self.extract_id_from_url(
                    self.safe_get_attr(team1_link, "href")
                )
            if team2_link:
                team2_name = self.safe_get_text(team2_link)
                team2_id = self.extract_id_from_url(
                    self.safe_get_attr(team2_link, "href")
                )

        # Get score
        score_elem = item.select_one(".result-score")
        score_text = self.safe_get_text(score_elem, "0 - 0")
        scores = re.findall(r"\d+", score_text)
        team1_score = int(scores[0]) if len(scores) >= 1 else 0
        team2_score = int(scores[1]) if len(scores) >= 2 else 0

        # Determine win/loss for our team
        is_team1 = team1_id == team_id
        our_score = team1_score if is_team1 else team2_score
        opp_score = team2_score if is_team1 else team1_score
        result = "W" if our_score > opp_score else ("L" if our_score < opp_score else "D")

        # Get event info
        event_elem = item.select_one(".event-name, .event")
        event_name = self.safe_get_text(event_elem)
        event_link = item.select_one("a[href*='/events/']")
        event_id = None
        if event_link:
            event_id = self.extract_id_from_url(
                self.safe_get_attr(event_link, "href"),
                r"/events/(\d+)/",
            )

        # Get match date (may have timestamp)
        date_elem = item.select_one(".date-cell [data-unix]")
        match_date = current_date
        if date_elem:
            unix_ts = self.safe_get_attr(date_elem, "data-unix")
            if unix_ts:
                try:
                    match_date = datetime.fromtimestamp(int(unix_ts) / 1000)
                except (ValueError, OSError):
                    pass

        return {
            "match_id": match_id,
            "date": match_date,
            "team1_id": team1_id,
            "team2_id": team2_id,
            "team1_name": team1_name,
            "team2_name": team2_name,
            "team1_score": team1_score,
            "team2_score": team2_score,
            "result": result,
            "event_id": event_id,
            "event_name": event_name,
            "match_url": self.build_url(match_url),
        }

    async def scrape(
        self,
        team_id: int,
        resume_from_page: int = 1,
        max_pages: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Main scrape method.

        Args:
            team_id: Team ID to scrape.
            resume_from_page: Page to resume from.
            max_pages: Maximum pages to scrape.

        Returns:
            List of match info dictionaries.
        """
        return await self.scrape_team_results(team_id, resume_from_page, max_pages)
