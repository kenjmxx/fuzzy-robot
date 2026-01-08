"""Tests for base scraper functionality."""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from bs4 import BeautifulSoup

from src.scrapers.base import BaseScraper, ParseError


class ConcreteScraper(BaseScraper):
    """Concrete implementation for testing."""

    async def scrape(self):
        return []


@pytest.fixture
def mock_http_client():
    """Create mock HTTP client."""
    return AsyncMock()


@pytest.fixture
def mock_db_client():
    """Create mock database client."""
    return AsyncMock()


@pytest.fixture
def scraper(mock_http_client, mock_db_client):
    """Create scraper instance."""
    return ConcreteScraper(mock_http_client, mock_db_client)


class TestBaseScraper:
    """Tests for BaseScraper."""

    def test_build_url(self, scraper):
        """Test URL building."""
        url = scraper.build_url("/team/4608/navi")
        assert url == "https://www.hltv.org/team/4608/navi"

    def test_build_url_absolute(self, scraper):
        """Test building absolute URL."""
        url = scraper.build_url("/matches/123/test")
        assert url.startswith("https://www.hltv.org")

    def test_extract_id_from_url(self, scraper):
        """Test extracting ID from URL."""
        url = "/team/4608/natus-vincere"
        team_id = scraper.extract_id_from_url(url)
        assert team_id == 4608

    def test_extract_id_from_url_custom_pattern(self, scraper):
        """Test extracting ID with custom pattern."""
        url = "/matches/2371234/navi-vs-faze"
        match_id = scraper.extract_id_from_url(url, r"/matches/(\d+)/")
        assert match_id == 2371234

    def test_extract_id_from_url_no_match(self, scraper):
        """Test extracting ID when no match."""
        url = "/about"
        result = scraper.extract_id_from_url(url)
        assert result is None

    def test_parse_date_standard_format(self, scraper):
        """Test parsing standard date format."""
        date = scraper.parse_date("2025-06-15")
        assert date is not None
        assert date.year == 2025
        assert date.month == 6
        assert date.day == 15

    def test_parse_date_slash_format(self, scraper):
        """Test parsing slash date format."""
        date = scraper.parse_date("15/06/2025")
        assert date is not None
        assert date.year == 2025

    def test_parse_date_text_format(self, scraper):
        """Test parsing text date format."""
        date = scraper.parse_date("June 15, 2025")
        assert date is not None
        assert date.month == 6

    def test_parse_date_unix_timestamp(self, scraper):
        """Test parsing Unix timestamp."""
        # Timestamp for 2025-06-15
        ts = "1750000000000"
        date = scraper.parse_date(ts)
        assert date is not None
        assert date.year >= 2025

    def test_parse_date_invalid(self, scraper):
        """Test parsing invalid date."""
        date = scraper.parse_date("not a date")
        assert date is None

    def test_safe_get_text(self, scraper):
        """Test safe text extraction."""
        html = "<div><span>  Test Text  </span></div>"
        soup = BeautifulSoup(html, "lxml")
        elem = soup.select_one("span")

        text = scraper.safe_get_text(elem)
        assert text == "Test Text"

    def test_safe_get_text_none(self, scraper):
        """Test safe text extraction with None element."""
        text = scraper.safe_get_text(None, default="default")
        assert text == "default"

    def test_safe_get_text_no_strip(self, scraper):
        """Test safe text extraction without stripping."""
        html = "<span>  text  </span>"
        soup = BeautifulSoup(html, "lxml")
        elem = soup.select_one("span")

        text = scraper.safe_get_text(elem, strip=False)
        assert "  " in text

    def test_safe_get_attr(self, scraper):
        """Test safe attribute extraction."""
        html = '<a href="/team/4608">Link</a>'
        soup = BeautifulSoup(html, "lxml")
        elem = soup.select_one("a")

        href = scraper.safe_get_attr(elem, "href")
        assert href == "/team/4608"

    def test_safe_get_attr_none(self, scraper):
        """Test safe attribute extraction with None element."""
        attr = scraper.safe_get_attr(None, "href", default="default")
        assert attr == "default"

    def test_safe_get_attr_missing(self, scraper):
        """Test safe attribute extraction when attribute missing."""
        html = "<a>Link</a>"
        soup = BeautifulSoup(html, "lxml")
        elem = soup.select_one("a")

        href = scraper.safe_get_attr(elem, "href", default="none")
        assert href == "none"

    def test_validate_container_found(self, scraper):
        """Test validating container when found."""
        html = '<div class="results-holder"><p>Content</p></div>'
        soup = BeautifulSoup(html, "lxml")

        container = scraper.validate_container(soup, ".results-holder")
        assert container is not None

    def test_validate_container_not_found(self, scraper):
        """Test validating container when not found."""
        html = "<div><p>Content</p></div>"
        soup = BeautifulSoup(html, "lxml")

        with pytest.raises(ParseError):
            scraper.validate_container(soup, ".nonexistent")

    def test_is_within_date_range(self, scraper):
        """Test date range check."""
        # Target year is 2025 by default
        date_in_range = datetime(2025, 6, 15)
        date_out_of_range = datetime(2024, 6, 15)

        assert scraper.is_within_date_range(date_in_range) is True
        assert scraper.is_within_date_range(date_out_of_range) is False

    def test_metrics_tracking(self, scraper):
        """Test metrics tracking."""
        scraper.start_metrics()

        scraper._metrics["pages_scraped"] = 10
        scraper._metrics["items_parsed"] = 50
        scraper._metrics["errors"] = 2

        metrics = scraper.get_metrics()

        assert metrics["pages_scraped"] == 10
        assert metrics["items_parsed"] == 50
        assert metrics["errors"] == 2
        assert "elapsed_seconds" in metrics

    def test_metrics_rate_calculation(self, scraper):
        """Test metrics rate calculation."""
        scraper.start_metrics()
        scraper._metrics["pages_scraped"] = 60

        # Simulate 1 minute elapsed
        from datetime import timedelta

        scraper._metrics["start_time"] = datetime.utcnow() - timedelta(minutes=1)

        metrics = scraper.get_metrics()

        assert "pages_per_minute" in metrics
        assert metrics["pages_per_minute"] >= 50  # Approximately 60
