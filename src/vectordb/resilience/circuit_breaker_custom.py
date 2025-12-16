"""Custom circuit breaker implementation for async/await.

Simple, clean implementation that works properly with FastAPI and async functions.
"""

import asyncio
import logging
import time
from enum import IntEnum
from functools import wraps
from typing import Any, Callable, TypeVar

from prometheus_client import Counter, Gauge
from prometheus_client import REGISTRY as _REGISTRY

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


class CircuitState(IntEnum):
    """Circuit breaker states."""

    CLOSED = 0  # Normal operation
    OPEN = 1  # Blocking requests
    HALF_OPEN = 2  # Testing recovery


def _get_or_create_gauge(name: str, documentation: str, labelnames: list[str]) -> Gauge:
    """Get existing gauge or create new one."""
    if name in _REGISTRY._names_to_collectors:
        return _REGISTRY._names_to_collectors[name]  # type: ignore
    return Gauge(name, documentation, labelnames)


def _get_or_create_counter(name: str, documentation: str, labelnames: list[str]) -> Counter:
    """Get existing counter or create new one."""
    if name in _REGISTRY._names_to_collectors:
        return _REGISTRY._names_to_collectors[name]  # type: ignore
    return Counter(name, documentation, labelnames)


# Prometheus metrics
circuit_breaker_state = _get_or_create_gauge(
    "circuit_breaker_state",
    "Current circuit breaker state (0=closed, 1=open, 2=half_open)",
    ["service_name"],
)

circuit_breaker_failures_total = _get_or_create_counter(
    "circuit_breaker_failures_total",
    "Total number of failed calls",
    ["service_name"],
)

circuit_breaker_successes_total = _get_or_create_counter(
    "circuit_breaker_successes_total",
    "Total number of successful calls",
    ["service_name"],
)

circuit_breaker_state_transitions_total = _get_or_create_counter(
    "circuit_breaker_state_transitions_total",
    "Total number of state transitions",
    ["service_name", "from_state", "to_state"],
)


class CircuitBreakerError(Exception):
    """Raised when circuit breaker is open."""

    pass


class CircuitBreaker:
    """Simple circuit breaker for async functions.

    Configuration:
        - failure_threshold: Consecutive failures to open circuit (default: 5)
        - reset_timeout: Seconds to wait in open state (default: 30)
        - success_threshold: Successes needed to close from half_open (default: 2)

    Example:
        >>> breaker = CircuitBreaker("cohere_api", failure_threshold=5, reset_timeout=30)
        >>>
        >>> @breaker.protect
        >>> async def call_api():
        ...     return await client.post(...)
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        reset_timeout: int = 30,
        success_threshold: int = 2,
    ):
        """Initialize circuit breaker.

        Args:
            name: Unique identifier for this circuit breaker
            failure_threshold: Number of consecutive failures to open circuit
            reset_timeout: Seconds to wait before trying half_open
            success_threshold: Successful calls needed in half_open to close
        """
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.success_threshold = success_threshold

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: float | None = None
        self._lock = asyncio.Lock()

        # Initialize Prometheus metrics
        circuit_breaker_state.labels(service_name=self.name).set(CircuitState.CLOSED)

        logger.info(
            f"CircuitBreaker '{name}' initialized: "
            f"failure_threshold={failure_threshold}, "
            f"reset_timeout={reset_timeout}s, "
            f"success_threshold={success_threshold}"
        )

    async def _transition_to(self, new_state: CircuitState) -> None:
        """Transition to a new state with logging and metrics."""
        if self._state == new_state:
            return

        old_state = self._state
        self._state = new_state

        logger.warning(
            f"Circuit breaker '{self.name}' transition: {old_state.name} → {new_state.name}"
        )

        # Update Prometheus metrics
        circuit_breaker_state.labels(service_name=self.name).set(new_state)
        circuit_breaker_state_transitions_total.labels(
            service_name=self.name, from_state=old_state.name, to_state=new_state.name
        ).inc()

    async def _on_success(self) -> None:
        """Handle successful call."""
        async with self._lock:
            circuit_breaker_successes_total.labels(service_name=self.name).inc()

            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self.success_threshold:
                    await self._transition_to(CircuitState.CLOSED)
                    self._failure_count = 0
                    self._success_count = 0
            elif self._state == CircuitState.CLOSED:
                # Reset failure count on success
                self._failure_count = 0

    async def _on_failure(self) -> None:
        """Handle failed call."""
        async with self._lock:
            circuit_breaker_failures_total.labels(service_name=self.name).inc()
            self._failure_count += 1
            self._last_failure_time = time.time()

            if self._state == CircuitState.HALF_OPEN:
                # Any failure in half_open goes back to open
                await self._transition_to(CircuitState.OPEN)
                self._success_count = 0
            elif self._state == CircuitState.CLOSED:
                if self._failure_count >= self.failure_threshold:
                    await self._transition_to(CircuitState.OPEN)

    async def _should_attempt_reset(self) -> bool:
        """Check if we should try half_open state."""
        if self._state != CircuitState.OPEN:
            return False

        if self._last_failure_time is None:
            return False

        return (time.time() - self._last_failure_time) >= self.reset_timeout

    def protect(self, func: F) -> F:
        """Decorator to protect an async function.

        Args:
            func: Async function to protect

        Returns:
            Wrapped function with circuit breaker protection
        """

        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Check if we should transition to half_open
            if await self._should_attempt_reset():
                async with self._lock:
                    if self._state == CircuitState.OPEN:
                        await self._transition_to(CircuitState.HALF_OPEN)
                        self._success_count = 0

            # Check if circuit is open
            if self._state == CircuitState.OPEN:
                logger.error(f"Circuit breaker '{self.name}' is OPEN - request blocked")
                raise CircuitBreakerError(f"Circuit breaker '{self.name}' is open")

            # Execute the function
            try:
                result = await func(*args, **kwargs)
                await self._on_success()
                return result
            except Exception:
                await self._on_failure()
                raise

        return wrapper  # type: ignore

    @property
    def state(self) -> str:
        """Get current state name."""
        return self._state.name.lower()

    def get_stats(self) -> dict[str, Any]:
        """Get circuit breaker statistics."""
        return {
            "name": self.name,
            "state": self.state,
            "failure_count": self._failure_count,
            "failure_threshold": self.failure_threshold,
            "reset_timeout": self.reset_timeout,
        }


__all__ = ["CircuitBreaker", "CircuitBreakerError", "CircuitState"]
