"""Unit tests for circuit breaker with Prometheus metrics."""

import asyncio

import pytest
import pybreaker

from vectordb.resilience.circuit_breaker import CircuitBreaker, CircuitBreakerState


class TestCircuitBreaker:
    """Test circuit breaker functionality and state transitions."""

    @pytest.fixture
    def breaker(self):
        """Create a circuit breaker for testing."""
        return CircuitBreaker(
            name="test_service",
            failure_threshold=3,  # Open after 3 failures
            timeout_duration=1,  # Wait 1s before half_open
            success_threshold=2,  # Need 2 successes to close
        )

    @pytest.mark.asyncio
    async def test_successful_calls_keep_circuit_closed(self, breaker):
        """Test that successful calls keep the circuit in CLOSED state."""

        @breaker.protect
        async def successful_call():
            return "success"

        # Make several successful calls
        for _ in range(5):
            result = await successful_call()
            assert result == "success"

        # Circuit should remain closed
        assert breaker.current_state == "closed"

    @pytest.mark.asyncio
    async def test_failures_open_circuit(self, breaker):
        """Test that consecutive failures open the circuit."""

        @breaker.protect
        async def failing_call():
            raise ValueError("Simulated API failure")

        # Make calls that fail (should open circuit after 3 failures)
        for i in range(3):
            with pytest.raises(ValueError):
                await failing_call()

        # Circuit should now be open
        assert breaker.current_state == "open"

        # Next call should be blocked immediately (CircuitBreakerError)
        with pytest.raises(pybreaker.CircuitBreakerError):
            await failing_call()

    @pytest.mark.asyncio
    async def test_half_open_transition_after_timeout(self, breaker):
        """Test that circuit transitions to HALF_OPEN after timeout."""

        @breaker.protect
        async def failing_call():
            raise ValueError("Simulated API failure")

        # Open the circuit
        for _ in range(3):
            with pytest.raises(ValueError):
                await failing_call()

        assert breaker.current_state == "open"

        # Wait for timeout (1 second)
        await asyncio.sleep(1.1)

        # Circuit should try half_open on next call
        # (will fail and go back to open, but we can check the transition)
        with pytest.raises(ValueError):
            await failing_call()

        # After one more timeout, check state becomes half-open
        await asyncio.sleep(1.1)

        # The circuit should now allow a call (half-open state)
        # This call will fail and circuit goes back to open
        assert breaker.current_state in ["open", "half-open"]

    @pytest.mark.asyncio
    async def test_half_open_to_closed_after_successes(self, breaker):
        """Test that circuit closes after success threshold in HALF_OPEN."""
        call_count = 0

        @breaker.protect
        async def conditional_call():
            nonlocal call_count
            call_count += 1
            if call_count <= 3:
                raise ValueError("Fail first 3 calls")
            return "success"

        # Open the circuit (3 failures)
        for _ in range(3):
            with pytest.raises(ValueError):
                await conditional_call()

        assert breaker.current_state == "open"

        # Wait for timeout to allow half_open
        await asyncio.sleep(1.1)

        # Now calls should succeed (circuit will transition: half-open → closed)
        # Need 2 successful calls to close
        result1 = await conditional_call()
        assert result1 == "success"

        result2 = await conditional_call()
        assert result2 == "success"

        # Circuit should now be closed
        assert breaker.current_state == "closed"

    @pytest.mark.asyncio
    async def test_get_stats(self, breaker):
        """Test that circuit breaker statistics are tracked correctly."""

        @breaker.protect
        async def successful_call():
            return "success"

        # Make some successful calls
        await successful_call()
        await successful_call()

        # Check stats
        stats = breaker.get_stats()
        assert stats["name"] == "test_service"
        assert stats["state"] == "closed"
        assert stats["fail_count"] == 0
        assert stats["fail_max"] == 3
        assert stats["timeout_duration"] == 1

    @pytest.mark.asyncio
    async def test_mixed_success_and_failure(self, breaker):
        """Test that circuit handles mixed success/failure patterns."""
        call_count = 0

        @breaker.protect
        async def mixed_call():
            nonlocal call_count
            call_count += 1
            # Fail on calls 1 and 2, succeed on 3
            if call_count in [1, 2]:
                raise ValueError("Fail")
            return "success"

        # First two calls fail
        with pytest.raises(ValueError):
            await mixed_call()

        with pytest.raises(ValueError):
            await mixed_call()

        # Third call succeeds - should reset fail counter
        result = await mixed_call()
        assert result == "success"

        # Circuit should still be closed (only 2 consecutive failures, need 3)
        assert breaker.current_state == "closed"

    @pytest.mark.asyncio
    async def test_prometheus_metrics_updated(self, breaker):
        """Test that Prometheus metrics are updated on calls."""
        from vectordb.resilience.circuit_breaker import (
            circuit_breaker_state,
            circuit_breaker_successes_total,
        )

        @breaker.protect
        async def call():
            return "success"

        # Get initial metric values
        initial_successes = circuit_breaker_successes_total.labels(
            service_name="test_service"
        )._value.get()

        # Make a successful call
        await call()

        # Check that success counter incremented
        new_successes = circuit_breaker_successes_total.labels(
            service_name="test_service"
        )._value.get()
        assert new_successes == initial_successes + 1

        # State should still be CLOSED
        new_state = circuit_breaker_state.labels(service_name="test_service")._value.get()
        assert new_state == CircuitBreakerState.CLOSED
