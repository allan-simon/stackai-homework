"""Circuit breaker pattern for external API calls with Prometheus metrics.

This module provides a circuit breaker wrapper using pybreaker library
with integrated Prometheus metrics for monitoring. Designed for protecting
external API calls (Cohere, LLM providers) from cascading failures.

Circuit Breaker States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Too many failures, block requests immediately
    - HALF_OPEN: Testing if service recovered, allow limited requests

Metrics exposed:
    - Circuit breaker state (gauge: 0=closed, 1=open, 2=half_open)
    - Failure counts per service
    - Success counts per service
    - State transition counts

Configuration:
    - failure_threshold: Number of consecutive failures to open circuit (default: 5)
    - timeout_duration: Seconds to wait before trying half_open (default: 30)
    - success_threshold: Successful calls needed in half_open to close (default: 2)
"""

import logging
from enum import IntEnum
from functools import wraps
from typing import Any, Callable, TypeVar

import pybreaker
from prometheus_client import Counter, Gauge

from prometheus_client import REGISTRY as _REGISTRY

logger = logging.getLogger(__name__)

# Type variables for generic decorator
F = TypeVar("F", bound=Callable[..., Any])


class CircuitBreakerState(IntEnum):
    """Circuit breaker states for Prometheus metrics."""

    CLOSED = 0  # Normal operation
    OPEN = 1  # Blocking requests
    HALF_OPEN = 2  # Testing recovery


def _get_or_create_gauge(name: str, documentation: str, labelnames: list[str]) -> Gauge:
    """Get existing gauge or create new one.

    Prevents duplicate registration errors in testing environments.
    """
    if name in _REGISTRY._names_to_collectors:
        return _REGISTRY._names_to_collectors[name]  # type: ignore
    return Gauge(name, documentation, labelnames)


def _get_or_create_counter(name: str, documentation: str, labelnames: list[str]) -> Counter:
    """Get existing counter or create new one.

    Prevents duplicate registration errors in testing environments.
    """
    if name in _REGISTRY._names_to_collectors:
        return _REGISTRY._names_to_collectors[name]  # type: ignore
    return Counter(name, documentation, labelnames)


# Prometheus metrics - module level (singleton across all circuit breakers)
circuit_breaker_state = _get_or_create_gauge(
    "circuit_breaker_state",
    "Current circuit breaker state (0=closed, 1=open, 2=half_open)",
    ["service_name"],
)

circuit_breaker_failures_total = _get_or_create_counter(
    "circuit_breaker_failures_total",
    "Total number of failed calls through circuit breaker",
    ["service_name"],
)

circuit_breaker_successes_total = _get_or_create_counter(
    "circuit_breaker_successes_total",
    "Total number of successful calls through circuit breaker",
    ["service_name"],
)

circuit_breaker_state_transitions_total = _get_or_create_counter(
    "circuit_breaker_state_transitions_total",
    "Total number of state transitions",
    ["service_name", "from_state", "to_state"],
)


class CircuitBreaker:
    """Circuit breaker for external API calls with Prometheus monitoring.

    Wraps pybreaker's CircuitBreaker with Prometheus metrics integration.
    Protects external services (Cohere, LLM APIs) from cascading failures.

    Configuration parameters:
        - failure_threshold: Consecutive failures to open circuit (default: 5)
        - timeout_duration: Seconds to wait in open state (default: 30)
        - success_threshold: Successes needed to close from half_open (default: 2)

    Example:
        >>> # Create circuit breaker for Cohere embedding service
        >>> breaker = CircuitBreaker(
        ...     name="cohere_embedding",
        ...     failure_threshold=5,
        ...     timeout_duration=30
        ... )
        >>>
        >>> # Use as decorator
        >>> @breaker.protect
        ... async def call_cohere_api():
        ...     return await client.embed(...)
        >>>
        >>> # Check state
        >>> if breaker.current_state == "open":
        ...     logger.warning("Circuit breaker is open!")

    Kubernetes Integration:
        Circuit breaker state is exposed via /metrics endpoint:

        ```promql
        # Alert on open circuit breakers
        circuit_breaker_state{service_name="cohere_embedding"} == 1

        # Failure rate
        rate(circuit_breaker_failures_total[5m])

        # State transition frequency
        rate(circuit_breaker_state_transitions_total[1h])
        ```
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        timeout_duration: int = 30,
        success_threshold: int = 2,
    ):
        """Initialize circuit breaker with Prometheus metrics.

        Args:
            name: Unique identifier for this circuit breaker (e.g., "cohere_embedding")
            failure_threshold: Number of consecutive failures to open circuit
            timeout_duration: Seconds to wait in open state before trying half_open
            success_threshold: Successful calls needed in half_open to close circuit
        """
        self.name = name
        self._previous_state = "closed"

        # Create pybreaker instance with custom listeners
        self._breaker = pybreaker.CircuitBreaker(
            fail_max=failure_threshold,
            reset_timeout=timeout_duration,
            success_threshold=success_threshold,
            listeners=[self._state_change_listener()],
        )

        # Store thresholds for half_open → closed transition
        self._success_threshold = success_threshold
        self._half_open_successes = 0

        # Initialize Prometheus gauge
        circuit_breaker_state.labels(service_name=self.name).set(CircuitBreakerState.CLOSED)

        logger.info(
            f"CircuitBreaker '{name}' initialized: "
            f"failure_threshold={failure_threshold}, "
            f"timeout={timeout_duration}s, "
            f"success_threshold={success_threshold}"
        )

    def _state_change_listener(self):
        """Create a listener for circuit breaker state changes."""
        parent_self = self

        class StateChangeListener(pybreaker.CircuitBreakerListener):
            """Custom listener to track state changes."""

            def state_change(self, breaker, old_state, new_state):
                """Callback when circuit breaker state changes."""
                logger.warning(
                    f"Circuit breaker '{parent_self.name}' state transition: "
                    f"{old_state.name} → {new_state.name}"
                )

                # Map pybreaker states to our enum
                state_map = {
                    "closed": CircuitBreakerState.CLOSED,
                    "open": CircuitBreakerState.OPEN,
                    "half-open": CircuitBreakerState.HALF_OPEN,
                }

                # Update Prometheus gauge
                new_state_value = state_map.get(new_state.name, CircuitBreakerState.CLOSED)
                circuit_breaker_state.labels(service_name=parent_self.name).set(new_state_value)

                # Track transition in counter
                circuit_breaker_state_transitions_total.labels(
                    service_name=parent_self.name,
                    from_state=old_state.name,
                    to_state=new_state.name,
                ).inc()

                # Reset half_open success counter when entering half_open
                if new_state.name == "half-open":
                    parent_self._half_open_successes = 0

        return StateChangeListener()

    def protect(self, func: F) -> F:
        """Decorator to protect a function with the circuit breaker.

        Adapted from: https://www.aritro.in/post/fastapi-resiliency-circuit-breakers-rate-limiting-and-external-api-management/
        Uses pybreaker with async/await support.

        Args:
            func: Async function to protect

        Returns:
            Wrapped function with circuit breaker protection

        Example:
            >>> @breaker.protect
            ... async def call_external_api():
            ...     return await client.post(...)
        """

        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            import asyncio

            # Create a sync wrapper that pybreaker can track
            def sync_wrapper():
                # Get the running event loop
                loop = asyncio.get_event_loop()

                # Create a task and run it
                task = func(*args, **kwargs)

                # We need to return the coroutine result synchronously for pybreaker
                # Use asyncio.ensure_future to schedule it
                future = asyncio.ensure_future(task, loop=loop)

                # This is a hack - we return the future and will await it outside
                return future

            try:
                # Call through pybreaker which tracks success/failure
                future = self._breaker.call(sync_wrapper)

                # Await the actual result
                result = await future

                # Track success
                circuit_breaker_successes_total.labels(service_name=self.name).inc()

                return result

            except pybreaker.CircuitBreakerError:
                # Circuit is open - block the request
                logger.error(
                    f"Circuit breaker '{self.name}' is OPEN. "
                    f"Request blocked - service unavailable."
                )
                raise

            except Exception as e:
                # Track failure
                circuit_breaker_failures_total.labels(service_name=self.name).inc()
                logger.error(f"Call failed through circuit breaker '{self.name}': {e}")
                raise

        return wrapper  # type: ignore

    @property
    def current_state(self) -> str:
        """Get current circuit breaker state.

        Returns:
            State name: "closed", "open", or "half-open"
        """
        state = self._breaker.current_state
        # current_state might be a string or a state object depending on pybreaker version
        return state if isinstance(state, str) else state.name

    def get_stats(self) -> dict[str, Any]:
        """Get current circuit breaker statistics.

        Returns:
            Dictionary with:
                - state: Current state name
                - fail_count: Current failure count
                - fail_max: Failure threshold
                - timeout_duration: Timeout in seconds
        """
        return {
            "name": self.name,
            "state": self.current_state,
            "fail_count": self._breaker.fail_counter,
            "fail_max": self._breaker.fail_max,
            "reset_timeout": self._breaker.reset_timeout,
        }


__all__ = ["CircuitBreaker", "CircuitBreakerState"]
