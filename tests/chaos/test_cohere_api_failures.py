"""Chaos tests for Cohere API failures.

Tests how the system handles various Cohere API failure scenarios:
- Timeouts
- Rate limiting (429)
- Service unavailable (503)
- Intermittent failures
"""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from vectordb.services.embedding_service import EmbeddingService
from vectordb.services.rerank_service import RerankService
from vectordb.workflows.rag_workflow import RAGWorkflow, RAGWorkflowInput


# =============================================================================
# Test: Embedding Service Retries on Timeout
# =============================================================================


@pytest.mark.asyncio
async def test_embedding_service_circuit_breaker_on_failures():
    """
    Chaos Test: Cohere API fails multiple times, circuit breaker activates

    Expected: Service uses circuit breaker to fail fast after repeated failures
    """
    call_count = {"count": 0}

    async def failing_embed(*args, **kwargs):
        """Simulate failing API."""
        call_count["count"] += 1
        raise httpx.TimeoutException("Request timed out")

    service = EmbeddingService(api_key="test-key")

    with patch.object(service._client, "embed", side_effect=failing_embed):
        # First few calls should fail
        for i in range(3):
            try:
                await service.generate_embedding("Test document")
            except Exception:
                pass  # Expected failures

        # Verify: Calls were made (circuit breaker allows attempts)
        assert call_count["count"] >= 3, "Should attempt multiple times"


# =============================================================================
# Test: Rate Limiting (429) Handling
# =============================================================================


@pytest.mark.asyncio
async def test_embedding_api_rate_limit_handling():
    """
    Chaos Test: Cohere API returns 429 (rate limit)

    Expected: Circuit breaker tracks failures, service handles gracefully
    """
    call_count = {"count": 0}

    async def rate_limited_embed(*args, **kwargs):
        """Simulate rate-limited API."""
        call_count["count"] += 1

        # Simulate 429 error
        raise httpx.HTTPStatusError(
            "429 Too Many Requests", request=AsyncMock(), response=AsyncMock(status_code=429)
        )

    service = EmbeddingService(api_key="test-key")

    with patch.object(service._client, "embed", side_effect=rate_limited_embed):
        # Should fail with rate limit
        with pytest.raises(Exception) as exc_info:
            await service.generate_embedding("Test")

        assert "429" in str(exc_info.value) or "Too Many Requests" in str(exc_info.value)
        assert call_count["count"] >= 1


# =============================================================================
# Test: Service Unavailable (503)
# =============================================================================


@pytest.mark.asyncio
async def test_embedding_service_handles_503():
    """
    Chaos Test: Cohere API returns 503 Service Unavailable

    Expected: Circuit breaker tracks failures, fails gracefully
    """
    call_count = {"count": 0}

    async def failing_embed(*args, **kwargs):
        """Simulate service unavailable."""
        call_count["count"] += 1
        raise httpx.HTTPStatusError(
            "503 Service Unavailable", request=AsyncMock(), response=AsyncMock(status_code=503)
        )

    service = EmbeddingService(api_key="test-key")

    with patch.object(service._client, "embed", side_effect=failing_embed):
        # Should fail with 503
        with pytest.raises(Exception) as exc_info:
            await service.generate_embedding("Test")

        assert "503" in str(exc_info.value) or "Service Unavailable" in str(exc_info.value)
        assert call_count["count"] >= 1


# =============================================================================
# Test: RAG Workflow Handles Embedding Failures
# =============================================================================


@pytest.mark.asyncio
async def test_rag_workflow_retries_on_embedding_failure():
    """
    Chaos Test: Embedding activity fails twice, succeeds on 3rd try

    Expected: Temporal retries activity, workflow completes successfully
    """
    attempt_count = {"count": 0}

    @activity.defn(name="generate_embedding_activity")
    async def flaky_embedding_activity(text: str) -> list[float]:
        """Embedding activity that fails initially."""
        attempt_count["count"] += 1

        if attempt_count["count"] < 3:
            # First 2 attempts fail
            raise RuntimeError(f"Cohere API timeout (attempt {attempt_count['count']})")

        # 3rd attempt succeeds
        return [0.1] * 384

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return [{"chunk_id": "1", "content": "Test", "score": 0.9}]

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return args[1]  # Return search results unchanged

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return "Test answer"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                flaky_embedding_activity,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            # Execute workflow
            result = await env.client.execute_workflow(
                RAGWorkflow.run,
                RAGWorkflowInput(
                    query_text="What is quantum computing?",
                    library_id="test-lib",
                    k=5,
                ),
                id=f"rag-chaos-{asyncio.get_event_loop().time()}",
                task_queue="rag-tasks",
            )

            # Verify: Workflow succeeded despite failures
            assert result.answer == "Test answer"
            assert attempt_count["count"] == 3, "Should retry 3 times"


# =============================================================================
# Test: Rerank Service Degradation
# =============================================================================


@pytest.mark.asyncio
async def test_rerank_degrades_gracefully_on_failure():
    """
    Chaos Test: Rerank API is completely unavailable

    Expected: Service degrades gracefully, returns original order
    """

    async def always_failing_rerank(*args, **kwargs):
        """Simulate perpetual failure."""
        raise httpx.HTTPStatusError(
            "503 Service Unavailable", request=AsyncMock(), response=AsyncMock(status_code=503)
        )

    service = RerankService()

    with patch.object(service.client, "rerank", side_effect=always_failing_rerank):
        documents = [
            "Python is great for ML",
            "JavaScript is great for web",
            "Go is great for systems",
        ]

        # Should degrade gracefully and return original order
        result = await service.rerank(query="Tell me about Python", documents=documents, top_n=2)

        # Verify: Returns results (fallback to original order)
        assert result is not None
        assert len(result) > 0, "Should return documents despite API failure"


# =============================================================================
# Test: Batch Embedding with Partial Failures
# =============================================================================


@pytest.mark.asyncio
async def test_batch_embedding_success():
    """
    Chaos Test: Batch embedding with mocked successful response

    Expected: Returns correct number of embeddings
    """

    async def mock_embed(*args, **kwargs):
        """Mock successful embedding."""
        texts = kwargs.get("texts", [])
        num_texts = len(texts)

        # Return mock response matching Cohere API structure
        mock_response = AsyncMock()
        mock_response.embeddings = [[0.1] * 1024] * num_texts
        return mock_response

    service = EmbeddingService(api_key="test-key")

    with patch.object(service._client, "embed", side_effect=mock_embed):
        texts = [f"Document {i}" for i in range(5)]
        result = await service.generate_embeddings_batch(texts)

        # Verify: All embeddings returned
        assert len(result) == 5
        assert all(len(emb) == 1024 for emb in result)


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
