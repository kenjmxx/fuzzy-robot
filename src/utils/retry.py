"""Retry utilities for HLTV Parser."""

import asyncio
import random
from dataclasses import dataclass, field
from functools import wraps
from typing import Any, Callable, Optional, TypeVar

import structlog

logger = structlog.get_logger(__name__)

T = TypeVar("T")


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""

    max_attempts: int = 3
    base_delay: float = 2.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    jitter: bool = True
    jitter_range: tuple[float, float] = (0.5, 1.5)
    retryable_exceptions: tuple = field(
        default_factory=lambda: (Exception,)
    )
    non_retryable_exceptions: tuple = field(default_factory=tuple)

    def calculate_delay(self, attempt: int) -> float:
        """Calculate delay for a given attempt number.

        Args:
            attempt: Current attempt number (1-based).

        Returns:
            Delay in seconds.
        """
        delay = self.base_delay * (self.exponential_base ** (attempt - 1))
        delay = min(delay, self.max_delay)

        if self.jitter:
            jitter_multiplier = random.uniform(*self.jitter_range)
            delay *= jitter_multiplier

        return delay


async def with_retry(
    func: Callable[..., T],
    *args: Any,
    config: Optional[RetryConfig] = None,
    on_retry: Optional[Callable[[int, Exception, float], None]] = None,
    **kwargs: Any,
) -> T:
    """Execute an async function with retry logic.

    Args:
        func: Async function to execute.
        *args: Positional arguments for the function.
        config: Retry configuration. Uses default if not provided.
        on_retry: Optional callback called on each retry with
                  (attempt, exception, delay).
        **kwargs: Keyword arguments for the function.

    Returns:
        Result of the function.

    Raises:
        Exception: The last exception if all retries fail.
    """
    config = config or RetryConfig()
    last_exception: Optional[Exception] = None

    for attempt in range(1, config.max_attempts + 1):
        try:
            return await func(*args, **kwargs)

        except config.non_retryable_exceptions as e:
            logger.error(
                "non_retryable_error",
                error_type=type(e).__name__,
                error=str(e),
                attempt=attempt,
            )
            raise

        except config.retryable_exceptions as e:
            last_exception = e

            if attempt == config.max_attempts:
                logger.error(
                    "max_retries_exceeded",
                    error_type=type(e).__name__,
                    error=str(e),
                    attempts=attempt,
                )
                raise

            delay = config.calculate_delay(attempt)

            logger.warning(
                "retry_attempt",
                error_type=type(e).__name__,
                error=str(e),
                attempt=attempt,
                max_attempts=config.max_attempts,
                delay=delay,
            )

            if on_retry:
                on_retry(attempt, e, delay)

            await asyncio.sleep(delay)

    # Should not reach here, but for type safety
    if last_exception:
        raise last_exception
    raise RuntimeError("Unexpected retry loop exit")


def retry_decorator(
    config: Optional[RetryConfig] = None,
    on_retry: Optional[Callable[[int, Exception, float], None]] = None,
):
    """Decorator for adding retry logic to async functions.

    Args:
        config: Retry configuration.
        on_retry: Optional callback on retries.

    Returns:
        Decorated function.
    """
    config = config or RetryConfig()

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> T:
            return await with_retry(
                func,
                *args,
                config=config,
                on_retry=on_retry,
                **kwargs,
            )

        return wrapper

    return decorator


class RetryState:
    """Track retry state for a specific operation."""

    def __init__(self, operation_id: str, config: Optional[RetryConfig] = None):
        """Initialize retry state.

        Args:
            operation_id: Unique identifier for the operation.
            config: Retry configuration.
        """
        self.operation_id = operation_id
        self.config = config or RetryConfig()
        self.attempt = 0
        self.total_delay = 0.0
        self.errors: list[str] = []

    def record_attempt(self, error: Optional[Exception] = None) -> None:
        """Record an attempt.

        Args:
            error: Exception if attempt failed.
        """
        self.attempt += 1
        if error:
            self.errors.append(f"{type(error).__name__}: {str(error)}")

    def should_retry(self) -> bool:
        """Check if should retry.

        Returns:
            True if more retries available.
        """
        return self.attempt < self.config.max_attempts

    def get_delay(self) -> float:
        """Get delay before next retry.

        Returns:
            Delay in seconds.
        """
        delay = self.config.calculate_delay(self.attempt)
        self.total_delay += delay
        return delay

    def to_dict(self) -> dict:
        """Convert state to dictionary.

        Returns:
            State as dictionary.
        """
        return {
            "operation_id": self.operation_id,
            "attempt": self.attempt,
            "max_attempts": self.config.max_attempts,
            "total_delay": self.total_delay,
            "errors": self.errors,
        }
