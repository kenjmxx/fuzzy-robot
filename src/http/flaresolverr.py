"""FlareSolverr HTTP client for bypassing Cloudflare protection."""

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Optional

import httpx
import structlog
from fake_useragent import UserAgent
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.config import Settings, get_settings

logger = structlog.get_logger(__name__)


class FlareSolverrError(Exception):
    """Base exception for FlareSolverr errors."""

    pass


class FlareSolverrTimeoutError(FlareSolverrError):
    """Timeout error from FlareSolverr."""

    pass


class FlareSolverrChallengeError(FlareSolverrError):
    """Challenge could not be solved."""

    pass


class RateLimitError(FlareSolverrError):
    """Rate limit hit (HTTP 429)."""

    pass


@dataclass
class FlareSolverrResponse:
    """Response from FlareSolverr."""

    status: str
    solution_url: str
    html: str
    cookies: list[dict]
    user_agent: str
    response_time: float
    http_status: int


class FlareSolverrClient:
    """HTTP client that routes requests through FlareSolverr."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        session_id: Optional[str] = None,
    ):
        """Initialize FlareSolverr client.

        Args:
            settings: Application settings. Uses default if not provided.
            session_id: Optional FlareSolverr session ID for cookie persistence.
        """
        self.settings = settings or get_settings()
        self.session_id = session_id
        self._client: Optional[httpx.AsyncClient] = None
        self._ua = UserAgent()
        self._request_count = 0
        self._last_request_time: Optional[float] = None

    async def __aenter__(self) -> "FlareSolverrClient":
        """Async context manager entry."""
        self._client = httpx.AsyncClient(timeout=120.0)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _ensure_client(self) -> httpx.AsyncClient:
        """Ensure HTTP client is initialized."""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=120.0)
        return self._client

    async def _apply_rate_limit(self) -> None:
        """Apply rate limiting between requests."""
        if self._last_request_time is not None:
            elapsed = time.time() - self._last_request_time
            min_delay = self.settings.request_delay_min
            max_delay = self.settings.request_delay_max
            required_delay = random.uniform(min_delay, max_delay)

            if elapsed < required_delay:
                wait_time = required_delay - elapsed
                logger.debug(
                    "rate_limit_wait",
                    wait_time=wait_time,
                    request_count=self._request_count,
                )
                await asyncio.sleep(wait_time)

    def _get_random_user_agent(self) -> str:
        """Get a random user agent string."""
        return self._ua.random

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, RateLimitError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=60),
        reraise=True,
    )
    async def fetch(
        self,
        url: str,
        max_timeout: Optional[int] = None,
    ) -> FlareSolverrResponse:
        """Fetch a URL through FlareSolverr.

        Args:
            url: The URL to fetch.
            max_timeout: Optional custom timeout in milliseconds.

        Returns:
            FlareSolverrResponse with HTML content and metadata.

        Raises:
            FlareSolverrError: If the request fails.
            FlareSolverrTimeoutError: If the request times out.
            FlareSolverrChallengeError: If Cloudflare challenge fails.
            RateLimitError: If rate limited (HTTP 429).
        """
        await self._apply_rate_limit()

        client = await self._ensure_client()
        start_time = time.time()

        payload = {
            "cmd": "request.get",
            "url": url,
            "maxTimeout": max_timeout or self.settings.flaresolverr_timeout,
        }

        if self.session_id:
            payload["session"] = self.session_id

        logger.info(
            "flaresolverr_request",
            url=url,
            session_id=self.session_id,
            request_count=self._request_count + 1,
        )

        try:
            response = await client.post(
                self.settings.flaresolverr_url,
                json=payload,
                timeout=120.0,
            )

            self._last_request_time = time.time()
            self._request_count += 1
            response_time = time.time() - start_time

            if response.status_code == 429:
                logger.warning("rate_limit_hit", url=url)
                raise RateLimitError(f"Rate limited when fetching {url}")

            data = response.json()

            logger.info(
                "flaresolverr_response",
                url=url,
                status=data.get("status"),
                response_time=response_time,
                flaresolverr_status=response.status_code,
            )

            if data.get("status") != "ok":
                error_msg = data.get("message", "Unknown error")
                if "timeout" in error_msg.lower():
                    raise FlareSolverrTimeoutError(f"Timeout fetching {url}: {error_msg}")
                if "challenge" in error_msg.lower():
                    raise FlareSolverrChallengeError(
                        f"Challenge failed for {url}: {error_msg}"
                    )
                raise FlareSolverrError(f"FlareSolverr error for {url}: {error_msg}")

            solution = data.get("solution", {})

            return FlareSolverrResponse(
                status=data.get("status", "unknown"),
                solution_url=solution.get("url", url),
                html=solution.get("response", ""),
                cookies=solution.get("cookies", []),
                user_agent=solution.get("userAgent", ""),
                response_time=response_time,
                http_status=solution.get("status", 200),
            )

        except httpx.TimeoutException as e:
            logger.error(
                "flaresolverr_timeout",
                url=url,
                error=str(e),
            )
            raise FlareSolverrTimeoutError(f"HTTP timeout fetching {url}") from e

        except httpx.HTTPError as e:
            logger.error(
                "flaresolverr_http_error",
                url=url,
                error=str(e),
            )
            raise FlareSolverrError(f"HTTP error fetching {url}: {e}") from e

    async def create_session(self) -> str:
        """Create a new FlareSolverr session.

        Returns:
            Session ID string.
        """
        client = await self._ensure_client()

        payload = {"cmd": "sessions.create"}

        response = await client.post(
            self.settings.flaresolverr_url,
            json=payload,
        )

        data = response.json()

        if data.get("status") != "ok":
            raise FlareSolverrError(f"Failed to create session: {data.get('message')}")

        session_id = data.get("session")
        logger.info("session_created", session_id=session_id)

        self.session_id = session_id
        return session_id

    async def destroy_session(self) -> None:
        """Destroy the current FlareSolverr session."""
        if not self.session_id:
            return

        client = await self._ensure_client()

        payload = {
            "cmd": "sessions.destroy",
            "session": self.session_id,
        }

        try:
            await client.post(
                self.settings.flaresolverr_url,
                json=payload,
            )
            logger.info("session_destroyed", session_id=self.session_id)
        except Exception as e:
            logger.warning(
                "session_destroy_failed",
                session_id=self.session_id,
                error=str(e),
            )
        finally:
            self.session_id = None

    @property
    def stats(self) -> dict:
        """Get client statistics."""
        return {
            "request_count": self._request_count,
            "session_id": self.session_id,
            "last_request_time": self._last_request_time,
        }
