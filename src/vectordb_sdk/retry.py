"""Retry logic with exponential backoff for VectorDB SDK."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx

from .exceptions import VectorDBConnectionError, VectorDBNotLeaderError, VectorDBServerError

logger = logging.getLogger(__name__)

T = TypeVar("T")


class RetryConfig:
    """Configuration for retry behavior."""

    def __init__(
        self,
        max_attempts: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 10.0,
        exponential_base: float = 2.0,
    ):
        """Initialize retry configuration.

        Args:
            max_attempts: Maximum number of attempts (default: 3)
            base_delay: Initial delay in seconds (default: 1.0)
            max_delay: Maximum delay in seconds (default: 10.0)
            exponential_base: Base for exponential backoff (default: 2.0)
        """
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.exponential_base = exponential_base

    def get_delay(self, attempt: int) -> float:
        """Calculate delay for the given attempt number.

        Uses exponential backoff: delay = min(base_delay * (exponential_base ^ attempt), max_delay)

        Args:
            attempt: Attempt number (0-indexed)

        Returns:
            Delay in seconds
        """
        delay = self.base_delay * (self.exponential_base**attempt)
        return min(delay, self.max_delay)


async def retry_with_backoff(
    operation: Callable[[], Awaitable[T]],
    config: RetryConfig | None = None,
    idempotency_key: str | None = None,
) -> T:
    """Retry an operation with exponential backoff.

    Retries on:
    - 5xx server errors (500, 502, 503, 504)
    - Network errors (connection, DNS, timeout)
    - Rate limit errors (429) with respect to Retry-After header

    Does NOT retry on:
    - 4xx client errors (except 429 rate limit)
    - NotLeaderError (handled separately by _retry_on_leader_change)
    - Validation errors

    Args:
        operation: Async callable to retry
        config: Retry configuration (uses defaults if None)
        idempotency_key: Optional idempotency key for the operation

    Returns:
        Result from the operation

    Raises:
        Exception from the last attempt if all retries exhausted
    """
    if config is None:
        config = RetryConfig()

    last_exception: Exception | None = None

    for attempt in range(config.max_attempts):
        try:
            return await operation()

        except VectorDBServerError as e:
            # Retry on 5xx server errors
            last_exception = e
            if attempt >= config.max_attempts - 1:
                logger.error(
                    f"Server error after {config.max_attempts} attempts: {e}",
                    extra={"idempotency_key": idempotency_key},
                )
                raise

            delay = config.get_delay(attempt)
            logger.warning(
                f"Server error (5xx), retrying in {delay}s (attempt {attempt + 1}/{config.max_attempts}): {e}",
                extra={"idempotency_key": idempotency_key},
            )
            await asyncio.sleep(delay)

        except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError) as e:
            # Retry on network/timeout errors
            last_exception = e
            if attempt >= config.max_attempts - 1:
                logger.error(
                    f"Network error after {config.max_attempts} attempts: {e}",
                    extra={"idempotency_key": idempotency_key},
                )
                raise VectorDBConnectionError(
                    f"Connection error after {config.max_attempts} attempts: {e}"
                )

            delay = config.get_delay(attempt)
            logger.warning(
                f"Network error, retrying in {delay}s (attempt {attempt + 1}/{config.max_attempts}): {e}",
                extra={"idempotency_key": idempotency_key},
            )
            await asyncio.sleep(delay)

        except httpx.HTTPStatusError as e:
            # Check for rate limit (429)
            if e.response.status_code == 429:
                last_exception = e
                if attempt >= config.max_attempts - 1:
                    logger.error(
                        f"Rate limited after {config.max_attempts} attempts",
                        extra={"idempotency_key": idempotency_key},
                    )
                    raise VectorDBServerError("Rate limited", status_code=429)

                # Respect Retry-After header if present
                retry_after = e.response.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    delay = float(retry_after)
                else:
                    delay = config.get_delay(attempt)

                logger.warning(
                    f"Rate limited (429), retrying in {delay}s (attempt {attempt + 1}/{config.max_attempts})",
                    extra={"idempotency_key": idempotency_key},
                )
                await asyncio.sleep(delay)
            else:
                # Don't retry on other HTTP errors (4xx client errors)
                raise

        except VectorDBNotLeaderError:
            # Don't retry NotLeaderError here - let _retry_on_leader_change handle it
            raise

    # Should never reach here, but just in case
    if last_exception:
        raise last_exception
    raise RuntimeError("Retry loop exhausted without exception")
