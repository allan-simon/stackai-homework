"""Integration tests for SDK idempotency keys.

These tests verify that the SDK properly generates idempotency keys
and sends them in headers.

Note: Idempotency deduplication logic is tested at the state machine level
in tests/integration/test_idempotency.py, not at the SDK/HTTP level.
"""

import random
from unittest.mock import patch

import pytest
from httpx import ASGITransport

from vectordb.main import app
from vectordb_sdk import VectorDBClient
from vectordb_sdk.retry import RetryConfig


@pytest.fixture
async def client_with_retry(test_db, override_dependencies):
    """Create SDK client with custom retry config for testing."""
    transport = ASGITransport(app=app)
    # Use faster retry for tests
    retry_config = RetryConfig(max_attempts=3, base_delay=0.01, exponential_base=2.0)

    async with VectorDBClient(
        base_url="http://test",
        transport=transport,
        retry_config=retry_config,
    ) as client:
        yield client


class TestIdempotencyKeyGeneration:
    """Test that SDK auto-generates idempotency keys."""

    async def test_create_library_auto_generates_idempotency_key(self, client_with_retry):
        """Test that create_library auto-generates idempotency key if not provided."""
        # Patch the HTTP client to capture the request
        original_post = client_with_retry.client.post

        captured_headers = {}

        async def mock_post(*args, **kwargs):
            # Capture headers
            if "headers" in kwargs:
                captured_headers.update(kwargs["headers"])
            return await original_post(*args, **kwargs)

        with patch.object(client_with_retry.client, "post", side_effect=mock_post):
            library = await client_with_retry.create_library(
                name=f"test-idempotency-{random.randint(1000, 9999)}",
                description="Test idempotency key",
                vector_dimension=384,
            )

            # Verify idempotency key was sent
            assert "Idempotency-Key" in captured_headers
            assert captured_headers["Idempotency-Key"].startswith("ing_")
            assert len(captured_headers["Idempotency-Key"]) == 40

            # Cleanup
            await client_with_retry.delete_library(library["library_id"])

    async def test_create_library_uses_provided_idempotency_key(self, client_with_retry):
        """Test that create_library uses provided idempotency key."""
        original_post = client_with_retry.client.post

        captured_headers = {}

        async def mock_post(*args, **kwargs):
            if "headers" in kwargs:
                captured_headers.update(kwargs["headers"])
            return await original_post(*args, **kwargs)

        custom_key = "custom_test_key_12345"

        with patch.object(client_with_retry.client, "post", side_effect=mock_post):
            library = await client_with_retry.create_library(
                name=f"test-custom-key-{random.randint(1000, 9999)}",
                description="Test custom idempotency key",
                vector_dimension=384,
                idempotency_key=custom_key,
            )

            # Verify custom key was used
            assert captured_headers["Idempotency-Key"] == custom_key

            # Cleanup
            await client_with_retry.delete_library(library["library_id"])

    async def test_create_document_auto_generates_idempotency_key(self, client_with_retry):
        """Test that create_document auto-generates idempotency key."""
        # First create a library
        library = await client_with_retry.create_library(
            name=f"test-doc-key-{random.randint(1000, 9999)}",
            description="Test document idempotency",
            vector_dimension=384,
        )

        try:
            original_post = client_with_retry.client.post
            captured_headers = {}

            async def mock_post(*args, **kwargs):
                if "headers" in kwargs:
                    captured_headers.update(kwargs["headers"])
                return await original_post(*args, **kwargs)

            with patch.object(client_with_retry.client, "post", side_effect=mock_post):
                await client_with_retry.create_document(
                    library_id=library["library_id"],
                    title="Test Document",
                    content="Test content",
                )

                # Verify idempotency key was sent
                assert "Idempotency-Key" in captured_headers
                assert captured_headers["Idempotency-Key"].startswith("ing_")

        finally:
            await client_with_retry.delete_library(library["library_id"])

    async def test_create_chunk_auto_generates_idempotency_key(self, client_with_retry):
        """Test that create_chunk auto-generates idempotency key."""
        # Setup: create library and document
        library = await client_with_retry.create_library(
            name=f"test-chunk-key-{random.randint(1000, 9999)}",
            description="Test chunk idempotency",
            vector_dimension=384,
        )

        try:
            document = await client_with_retry.create_document(
                library_id=library["library_id"],
                title="Test Document",
                content="Test content for chunk",
            )

            original_post = client_with_retry.client.post
            captured_headers = {}

            async def mock_post(*args, **kwargs):
                if "headers" in kwargs:
                    captured_headers.update(kwargs["headers"])
                return await original_post(*args, **kwargs)

            random.seed(42)
            vector = [random.random() for _ in range(384)]

            with patch.object(client_with_retry.client, "post", side_effect=mock_post):
                await client_with_retry.create_chunk(
                    document_id=document["document_id"],
                    content="Test chunk",
                    vector=vector,
                )

                # Verify idempotency key was sent
                assert "Idempotency-Key" in captured_headers
                assert captured_headers["Idempotency-Key"].startswith("ing_")

        finally:
            await client_with_retry.delete_library(library["library_id"])

    async def test_different_operations_generate_different_keys(self, client_with_retry):
        """Test that different idempotency keys create different resources."""
        key1 = f"test_unique_1_{random.randint(10000, 99999)}"
        key2 = f"test_unique_2_{random.randint(10000, 99999)}"

        library1 = await client_with_retry.create_library(
            name=f"test-unique-1-{random.randint(1000, 9999)}",
            description="First library",
            vector_dimension=384,
            idempotency_key=key1,
        )

        try:
            library2 = await client_with_retry.create_library(
                name=f"test-unique-2-{random.randint(1000, 9999)}",
                description="Second library",
                vector_dimension=384,
                idempotency_key=key2,
            )

            try:
                # Should create two different libraries
                assert library1["library_id"] != library2["library_id"]
                assert library1["name"] != library2["name"]

            finally:
                await client_with_retry.delete_library(library2["library_id"])

        finally:
            await client_with_retry.delete_library(library1["library_id"])
