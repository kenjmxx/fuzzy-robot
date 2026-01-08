"""Configuration management using Pydantic Settings."""

from functools import lru_cache
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Supabase
    supabase_url: str = Field(..., description="Supabase project URL")
    supabase_key: SecretStr = Field(..., description="Supabase service role key")

    # FlareSolverr
    flaresolverr_url: str = Field(
        default="http://localhost:8191/v1",
        description="FlareSolverr API endpoint",
    )
    flaresolverr_timeout: int = Field(
        default=60000,
        description="FlareSolverr request timeout in milliseconds",
    )

    # Scraping behavior
    request_delay_min: float = Field(
        default=2.0,
        description="Minimum delay between requests in seconds",
    )
    request_delay_max: float = Field(
        default=5.0,
        description="Maximum delay between requests in seconds",
    )
    max_concurrent_requests: int = Field(
        default=5,
        description="Maximum number of concurrent requests",
    )
    max_retries: int = Field(
        default=3,
        description="Maximum number of retry attempts",
    )
    retry_backoff_base: float = Field(
        default=2.0,
        description="Base for exponential backoff calculation",
    )

    # Proxy (optional)
    proxy_url: Optional[str] = Field(
        default=None,
        description="Proxy URL for requests",
    )
    proxy_rotation_enabled: bool = Field(
        default=False,
        description="Enable proxy rotation",
    )

    # Logging
    log_level: str = Field(default="INFO", description="Logging level")
    log_format: str = Field(
        default="json",
        description="Log format: 'json' or 'console'",
    )

    # Sentry (optional)
    sentry_dsn: Optional[str] = Field(
        default=None,
        description="Sentry DSN for error tracking",
    )

    # Data configuration
    target_year: int = Field(
        default=2025,
        description="Target year for data collection",
    )
    batch_size: int = Field(
        default=100,
        description="Batch size for database inserts",
    )

    # HLTV URLs
    hltv_base_url: str = Field(
        default="https://www.hltv.org",
        description="HLTV base URL",
    )

    @property
    def target_year_start(self) -> str:
        """Start date of target year."""
        return f"{self.target_year}-01-01"

    @property
    def target_year_end(self) -> str:
        """End date of target year."""
        return f"{self.target_year}-12-31"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
