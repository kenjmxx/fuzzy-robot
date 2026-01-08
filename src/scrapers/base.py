"""Base scraper class for HLTV Parser."""

import re
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urljoin

import structlog
from bs4 import BeautifulSoup, Tag

from src.config import Settings, get_settings
from src.db import SupabaseClient
from src.http import FlareSolverrClient

logger = structlog.get_logger(__name__)


class ScraperError(Exception):
    """Base exception for scraper errors."""

    pass


class ParseError(ScraperError):
    """Error parsing HTML content."""

    pass


class BaseScraper(ABC):
    """Base class for all HLTV scrapers."""

    # CSS selectors for common elements (override in subclasses)
    RESULTS_CONTAINER_SELECTOR = ".results-holder"
    RESULT_ITEM_SELECTOR = ".result-con"

    def __init__(
        self,
        http_client: FlareSolverrClient,
        db_client: SupabaseClient,
        settings: Optional[Settings] = None,
    ):
        """Initialize base scraper.

        Args:
            http_client: FlareSolverr HTTP client.
            db_client: Supabase database client.
            settings: Application settings.
        """
        self.http = http_client
        self.db = db_client
        self.settings = settings or get_settings()
        self._metrics = {
            "pages_scraped": 0,
            "items_parsed": 0,
            "errors": 0,
            "start_time": None,
        }

    @property
    def base_url(self) -> str:
        """Get HLTV base URL."""
        return self.settings.hltv_base_url

    def build_url(self, path: str) -> str:
        """Build full URL from path.

        Args:
            path: URL path.

        Returns:
            Full URL.
        """
        return urljoin(self.base_url, path)

    async def fetch_page(self, url: str) -> BeautifulSoup:
        """Fetch and parse a page.

        Args:
            url: URL to fetch.

        Returns:
            BeautifulSoup parsed HTML.

        Raises:
            ScraperError: If fetch fails.
        """
        try:
            response = await self.http.fetch(url)
            self._metrics["pages_scraped"] += 1

            soup = BeautifulSoup(response.html, "lxml")

            # Log response info
            logger.debug(
                "page_fetched",
                url=url,
                response_time=response.response_time,
                http_status=response.http_status,
            )

            return soup

        except Exception as e:
            self._metrics["errors"] += 1
            logger.error("fetch_failed", url=url, error=str(e))
            raise ScraperError(f"Failed to fetch {url}: {e}") from e

    def parse_date(self, date_str: str) -> Optional[datetime]:
        """Parse date string from HLTV.

        Args:
            date_str: Date string in various formats.

        Returns:
            Parsed datetime or None.
        """
        formats = [
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%B %d, %Y",
            "%b %d, %Y",
            "%Y-%m-%dT%H:%M:%S",
        ]

        # Clean up the date string
        date_str = date_str.strip()

        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue

        # Try parsing relative dates or timestamps
        if date_str.isdigit():
            # Unix timestamp in milliseconds
            timestamp = int(date_str) / 1000
            return datetime.fromtimestamp(timestamp)

        logger.warning("date_parse_failed", date_str=date_str)
        return None

    def extract_id_from_url(self, url: str, pattern: str = r"/(\d+)/") -> Optional[int]:
        """Extract numeric ID from URL.

        Args:
            url: URL string.
            pattern: Regex pattern to match ID.

        Returns:
            Extracted ID or None.
        """
        match = re.search(pattern, url)
        if match:
            return int(match.group(1))
        return None

    def safe_get_text(
        self,
        element: Optional[Tag],
        default: str = "",
        strip: bool = True,
    ) -> str:
        """Safely get text content from element.

        Args:
            element: BeautifulSoup element.
            default: Default value if element is None.
            strip: Whether to strip whitespace.

        Returns:
            Text content or default.
        """
        if element is None:
            return default
        text = element.get_text()
        return text.strip() if strip else text

    def safe_get_attr(
        self,
        element: Optional[Tag],
        attr: str,
        default: str = "",
    ) -> str:
        """Safely get attribute from element.

        Args:
            element: BeautifulSoup element.
            attr: Attribute name.
            default: Default value.

        Returns:
            Attribute value or default.
        """
        if element is None:
            return default
        value = element.get(attr, default)
        if isinstance(value, list):
            return " ".join(value)
        return str(value) if value else default

    def validate_container(
        self,
        soup: BeautifulSoup,
        selector: str,
        name: str = "container",
    ) -> Tag:
        """Validate that expected container exists.

        Args:
            soup: BeautifulSoup parsed HTML.
            selector: CSS selector for container.
            name: Container name for error messages.

        Returns:
            Container element.

        Raises:
            ParseError: If container not found.
        """
        container = soup.select_one(selector)
        if container is None:
            raise ParseError(
                f"Expected {name} not found with selector: {selector}"
            )
        return container

    def is_within_date_range(self, date: datetime) -> bool:
        """Check if date is within target year.

        Args:
            date: Date to check.

        Returns:
            True if date is in target year.
        """
        return date.year == self.settings.target_year

    def start_metrics(self) -> None:
        """Start metrics tracking."""
        self._metrics["start_time"] = datetime.utcnow()
        self._metrics["pages_scraped"] = 0
        self._metrics["items_parsed"] = 0
        self._metrics["errors"] = 0

    def get_metrics(self) -> dict[str, Any]:
        """Get current metrics.

        Returns:
            Metrics dictionary.
        """
        metrics = self._metrics.copy()
        if metrics["start_time"]:
            elapsed = (datetime.utcnow() - metrics["start_time"]).total_seconds()
            metrics["elapsed_seconds"] = elapsed
            if elapsed > 0:
                metrics["pages_per_minute"] = (
                    metrics["pages_scraped"] / elapsed * 60
                )
                metrics["items_per_minute"] = (
                    metrics["items_parsed"] / elapsed * 60
                )
        return metrics

    @abstractmethod
    async def scrape(self, *args, **kwargs) -> Any:
        """Main scraping method to implement in subclasses."""
        pass

    async def __aenter__(self) -> "BaseScraper":
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        pass
