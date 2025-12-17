"""Unit tests for VectorDB SDK retry logic and idempotency keys."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from vectordb_sdk.exceptions import (
    VectorDBConnectionError,
    VectorDBNotLeaderError,
    VectorDBServerError,
)
from vectordb_sdk.idempotency import generate_idempotency_key
from vectordb_sdk.retry import RetryConfig, retry_with_backoff


class TestIdempotencyKeyGeneration:
    """Test idempotency key generation."""

    def test_generate_default_prefix(self):
        """Test generating key with default 'ing' prefix."""
        key = generate_idempotency_key()

        assert key.startswith("ing_")
        assert len(key) == 40  # "ing_" (4) + UUID v4 (36)

        # Verify UUID format
        uuid_part = key[4:]
        assert len(uuid_part) == 36
        assert uuid_part.count("-") == 4

    def test_generate_custom_prefix(self):
        """Test generating key with custom prefix."""
        key = generate_idempotency_key(prefix="test")

        assert key.startswith("test_")
        assert len(key) == 41  # "test_" (5) + UUID v4 (36)

    def test_generate_unique_keys(self):
        """Test that generated keys are unique."""
        keys = {generate_idempotency_key() for _ in range(1000)}

        # All keys should be unique
        assert len(keys) == 1000


class TestRetryConfig:
    """Test retry configuration."""

    def test_default_config(self):
        """Test default retry configuration values."""
        config = RetryConfig()

        assert config.max_attempts == 3
        assert config.base_delay == 1.0
        assert config.max_delay == 10.0
        assert config.exponential_base == 2.0

    def test_custom_config(self):
        """Test custom retry configuration."""
        config = RetryConfig(
            max_attempts=5,
            base_delay=0.5,
            max_delay=30.0,
            exponential_base=3.0,
        )

        assert config.max_attempts == 5
        assert config.base_delay == 0.5
        assert config.max_delay == 30.0
        assert config.exponential_base == 3.0

    def test_exponential_backoff_delay(self):
        """Test exponential backoff delay calculation."""
        config = RetryConfig(base_delay=1.0, exponential_base=2.0, max_delay=10.0)

        # First retry: 1.0 * 2^0 = 1.0
        assert config.get_delay(0) == 1.0

        # Second retry: 1.0 * 2^1 = 2.0
        assert config.get_delay(1) == 2.0

        # Third retry: 1.0 * 2^2 = 4.0
        assert config.get_delay(2) == 4.0

        # Fourth retry: 1.0 * 2^3 = 8.0
        assert config.get_delay(3) == 8.0

        # Fifth retry: 1.0 * 2^4 = 16.0, but capped at max_delay (10.0)
        assert config.get_delay(4) == 10.0

    def test_max_delay_cap(self):
        """Test that delays are capped at max_delay."""
        config = RetryConfig(base_delay=5.0, exponential_base=2.0, max_delay=6.0)

        # First retry: 5.0 * 2^0 = 5.0 (under max)
        assert config.get_delay(0) == 5.0

        # Second retry: 5.0 * 2^1 = 10.0, but capped at 6.0
        assert config.get_delay(1) == 6.0


class TestRetryWithBackoff:
    """Test retry_with_backoff function."""

    async def test_success_on_first_attempt(self):
        """Test operation succeeds on first attempt (no retry)."""
        operation = AsyncMock(return_value="success")
        config = RetryConfig(max_attempts=3)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 1

    async def test_retry_on_server_error_5xx(self):
        """Test retry on 5xx server errors."""
        operation = AsyncMock(
            side_effect=[
                VectorDBServerError("Server error", status_code=500),
                VectorDBServerError("Server error", status_code=503),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)  # Fast delays for testing

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 3

    async def test_retry_exhausted_on_server_error(self):
        """Test all retries exhausted on persistent server error."""
        operation = AsyncMock(side_effect=VectorDBServerError("Server error", status_code=500))
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        with pytest.raises(VectorDBServerError):
            await retry_with_backoff(operation, config)

        assert operation.call_count == 3

    async def test_retry_on_timeout_error(self):
        """Test retry on timeout errors."""
        operation = AsyncMock(
            side_effect=[
                httpx.TimeoutException("Timeout"),
                httpx.TimeoutException("Timeout"),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 3

    async def test_retry_on_connect_error(self):
        """Test retry on connection errors."""
        operation = AsyncMock(
            side_effect=[
                httpx.ConnectError("Connection failed"),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 2

    async def test_retry_on_read_error(self):
        """Test retry on read errors."""
        operation = AsyncMock(
            side_effect=[
                httpx.ReadError("Read failed"),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 2

    async def test_connection_error_wrapping(self):
        """Test that network errors are wrapped in VectorDBConnectionError."""
        operation = AsyncMock(side_effect=httpx.ConnectError("Connection failed"))
        config = RetryConfig(max_attempts=2, base_delay=0.01)

        with pytest.raises(VectorDBConnectionError) as exc_info:
            await retry_with_backoff(operation, config)

        assert "Connection error after 2 attempts" in str(exc_info.value)
        assert operation.call_count == 2

    async def test_retry_on_rate_limit_429(self):
        """Test retry on rate limit (429) errors."""
        # Mock HTTP response with 429 status
        response = MagicMock()
        response.status_code = 429
        response.headers = {}

        http_error = httpx.HTTPStatusError(
            "Rate limited",
            request=MagicMock(),
            response=response,
        )

        operation = AsyncMock(
            side_effect=[
                http_error,
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 2

    async def test_rate_limit_respects_retry_after_header(self):
        """Test that rate limit retry respects Retry-After header."""
        # Mock HTTP response with 429 and Retry-After header
        response = MagicMock()
        response.status_code = 429
        response.headers = {"Retry-After": "2"}

        http_error = httpx.HTTPStatusError(
            "Rate limited",
            request=MagicMock(),
            response=response,
        )

        operation = AsyncMock(
            side_effect=[
                http_error,
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        start_time = asyncio.get_event_loop().time()
        result = await retry_with_backoff(operation, config)
        elapsed = asyncio.get_event_loop().time() - start_time

        assert result == "success"
        assert operation.call_count == 2
        # Should wait approximately 2 seconds (from Retry-After header)
        assert elapsed >= 1.9  # Allow small timing variance

    async def test_rate_limit_exhausted(self):
        """Test rate limit retries exhausted."""
        response = MagicMock()
        response.status_code = 429
        response.headers = {}

        http_error = httpx.HTTPStatusError(
            "Rate limited",
            request=MagicMock(),
            response=response,
        )

        operation = AsyncMock(side_effect=http_error)
        config = RetryConfig(max_attempts=2, base_delay=0.01)

        with pytest.raises(VectorDBServerError) as exc_info:
            await retry_with_backoff(operation, config)

        assert exc_info.value.status_code == 429
        assert operation.call_count == 2

    async def test_no_retry_on_4xx_client_errors(self):
        """Test NO retry on 4xx client errors (except 429)."""
        # Mock HTTP response with 400 status
        response = MagicMock()
        response.status_code = 400

        http_error = httpx.HTTPStatusError(
            "Bad request",
            request=MagicMock(),
            response=response,
        )

        operation = AsyncMock(side_effect=http_error)
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        with pytest.raises(httpx.HTTPStatusError):
            await retry_with_backoff(operation, config)

        # Should fail immediately without retry
        assert operation.call_count == 1

    async def test_no_retry_on_404_not_found(self):
        """Test NO retry on 404 Not Found."""
        response = MagicMock()
        response.status_code = 404

        http_error = httpx.HTTPStatusError(
            "Not found",
            request=MagicMock(),
            response=response,
        )

        operation = AsyncMock(side_effect=http_error)
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        with pytest.raises(httpx.HTTPStatusError):
            await retry_with_backoff(operation, config)

        assert operation.call_count == 1

    async def test_not_leader_error_passthrough(self):
        """Test that NotLeaderError is NOT caught by retry logic."""
        operation = AsyncMock(
            side_effect=VectorDBNotLeaderError(
                "Not the leader",
                leader_id="node-2",
            )
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        with pytest.raises(VectorDBNotLeaderError):
            await retry_with_backoff(operation, config)

        # Should fail immediately without retry (let _retry_on_leader_change handle it)
        assert operation.call_count == 1

    async def test_exponential_backoff_timing(self):
        """Test that exponential backoff timing is correct."""
        operation = AsyncMock(
            side_effect=[
                VectorDBServerError("Server error", status_code=500),
                VectorDBServerError("Server error", status_code=500),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.1, exponential_base=2.0)

        start_time = asyncio.get_event_loop().time()
        result = await retry_with_backoff(operation, config)
        elapsed = asyncio.get_event_loop().time() - start_time

        assert result == "success"
        assert operation.call_count == 3

        # Expected delays: 0.1s (first retry) + 0.2s (second retry) = 0.3s
        assert elapsed >= 0.29  # Allow small timing variance
        assert elapsed < 0.5  # Should not take too long

    async def test_default_config_used_when_none(self):
        """Test that default RetryConfig is used when config is None."""
        operation = AsyncMock(
            side_effect=[
                VectorDBServerError("Server error", status_code=500),
                "success",
            ]
        )

        # Pass None for config - should use defaults (max_attempts=3, base_delay=1.0)
        result = await retry_with_backoff(operation, config=None, idempotency_key="test_key")

        assert result == "success"
        assert operation.call_count == 2

    async def test_idempotency_key_logging(self):
        """Test that idempotency key is included in log messages."""
        operation = AsyncMock(
            side_effect=[
                VectorDBServerError("Server error", status_code=500),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=3, base_delay=0.01)

        with patch("vectordb_sdk.retry.logger") as mock_logger:
            result = await retry_with_backoff(
                operation,
                config,
                idempotency_key="test_idempotency_key_123",
            )

            assert result == "success"

            # Verify logger.warning was called with idempotency_key in extra
            mock_logger.warning.assert_called_once()
            call_args = mock_logger.warning.call_args
            assert call_args[1]["extra"]["idempotency_key"] == "test_idempotency_key_123"

    async def test_mixed_error_types_retry(self):
        """Test retry with mixed error types."""
        operation = AsyncMock(
            side_effect=[
                httpx.TimeoutException("Timeout"),
                VectorDBServerError("Server error", status_code=503),
                httpx.ConnectError("Connection failed"),
                "success",
            ]
        )
        config = RetryConfig(max_attempts=5, base_delay=0.01)

        result = await retry_with_backoff(operation, config)

        assert result == "success"
        assert operation.call_count == 4
