"""Resilience patterns for external API calls.

This package provides resilience patterns like circuit breaker
to protect against cascading failures from external dependencies.
"""

from .circuit_breaker_custom import CircuitBreaker, CircuitBreakerError, CircuitState

__all__ = ["CircuitBreaker", "CircuitBreakerError", "CircuitState"]
