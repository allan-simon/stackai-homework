"""Unit tests for circuit breaker with Prometheus metrics."""

import asyncio
from unittest.mock import patch

import pytest

from vectordb.resilience.circuit_breaker_custom import (
    CircuitBreaker,
    CircuitBreakerError,
)


class TestCircuitBreaker:
    """Test circuit breaker functionality and state transitions."""

    @pytest.fixture
    def breaker(self):
        """Create a circuit breaker for testing."""
        return CircuitBreaker(
            name="test_service",
            failure_threshold=3,  # Open after 3 failures
            reset_timeout=1,  # Wait 1s before half_open
            success_threshold=2,  # Need 2 successes to close
        )

    async def _wait_for_state(
        self, breaker: CircuitBreaker, expected_state: str, timeout: float = 2.0
    ) -> None:
        """Wait for circuit breaker to reach expected state with timeout.

        Args:
            breaker: Circuit breaker to check
            expected_state: Expected state name
            timeout: Maximum time to wait in seconds

        Raises:
            AssertionError: If state not reached within timeout
        """
        start = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start < timeout:
            if breaker.state == expected_state:
                return
            await asyncio.sleep(0.05)  # Poll every 50ms
        raise AssertionError(
            f"Circuit breaker did not reach state '{expected_state}' within {timeout}s. "
            f"Current state: {breaker.state}"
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
        assert breaker.state == "closed"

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
        assert breaker.state == "open"

        # Next call should be blocked immediately (CircuitBreakerError)
        with pytest.raises(CircuitBreakerError):
            await failing_call()

    @pytest.mark.asyncio
    async def test_half_open_transition_after_timeout(self, breaker):
        """Test that circuit transitions to HALF_OPEN after timeout."""
        current_time = 1000.0

        with patch("time.time", return_value=current_time):

            @breaker.protect
            async def failing_call():
                raise ValueError("Simulated API failure")

            # Open the circuit
            for _ in range(3):
                with pytest.raises(ValueError):
                    await failing_call()

            assert breaker.state == "open"

        # Advance time past reset timeout (1 second)
        current_time += 1.5
        with patch("time.time", return_value=current_time):
            # Next call should transition to half_open, then fail and go back to open
            with pytest.raises(ValueError):
                await failing_call()

            # Verify it went back to open after failure in half_open
            assert breaker.state == "open"

    @pytest.mark.asyncio
    async def test_half_open_to_closed_after_successes(self, breaker):
        """Test that circuit closes after success threshold in HALF_OPEN."""
        current_time = 1000.0
        call_count = 0

        with patch("time.time", return_value=current_time):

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

            assert breaker.state == "open"

        # Advance time past reset timeout
        current_time += 1.5
        with patch("time.time", return_value=current_time):
            # Now calls should succeed (circuit will transition: half-open → closed)
            # Need 2 successful calls to close
            result1 = await conditional_call()
            assert result1 == "success"

            result2 = await conditional_call()
            assert result2 == "success"

            # Circuit should now be closed
            await self._wait_for_state(breaker, "closed")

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
        assert stats["failure_count"] == 0
        assert stats["failure_threshold"] == 3
        assert stats["reset_timeout"] == 1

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
        assert breaker.state == "closed"

    @pytest.mark.asyncio
    async def test_circuit_breaker_blocks_when_open(self, breaker):
        """Test that circuit breaker blocks calls when open (behavior test)."""

        @breaker.protect
        async def failing_call():
            raise ValueError("Simulated API failure")

        @breaker.protect
        async def successful_call():
            return "success"

        # Open the circuit with failures
        for _ in range(3):
            with pytest.raises(ValueError):
                await failing_call()

        # Verify circuit is open
        assert breaker.state == "open"

        # Test behavior: circuit should block ALL calls (even potentially successful ones)
        with pytest.raises(CircuitBreakerError) as exc_info:
            await successful_call()

        # Verify the error message indicates circuit is open
        assert "open" in str(exc_info.value).lower()

        # Verify stats show failures were tracked
        stats = breaker.get_stats()
        assert stats["failure_count"] >= 3
        assert stats["state"] == "open"
