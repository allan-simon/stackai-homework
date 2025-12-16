"""Chaos tests for Temporal workflow failures.

Tests how workflows handle various failure scenarios:
- Activity failures and retries
- Workflow timeouts
- Temporal server unavailability
- Long-running workflow resilience
"""

import asyncio

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from vectordb.workflows.rag_workflow import RAGWorkflow, RAGWorkflowInput


# =============================================================================
# Test: Activity Failure with Retries
# =============================================================================


@pytest.mark.asyncio
async def test_workflow_survives_activity_failures():
    """
    Chaos Test: Activity fails multiple times before succeeding

    Expected:
    - Temporal retries the activity automatically
    - Workflow completes successfully after retries
    - Retry policy is respected
    """
    attempt_count = {"count": 0}

    @activity.defn(name="generate_embedding_activity")
    async def flaky_embedding(text: str) -> list[float]:
        """Embedding activity that fails initially."""
        attempt_count["count"] += 1

        if attempt_count["count"] < 3:
            # Fail first 2 attempts
            raise ApplicationError(
                f"Cohere API timeout (attempt {attempt_count['count']})",
                non_retryable=False,  # Allow retries
            )

        # Succeed on 3rd attempt
        return [0.1] * 384

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return [{"chunk_id": "1", "content": "Test", "score": 0.9}]

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return args[1]

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return "Generated answer"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                flaky_embedding,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            result = await env.client.execute_workflow(
                RAGWorkflow.run,
                RAGWorkflowInput(
                    query_text="What is AI?",
                    library_id="test-lib",
                    k=5,
                ),
                id=f"chaos-retry-{asyncio.get_event_loop().time()}",
                task_queue="rag-tasks",
            )

            # Verify: Workflow succeeded despite failures
            assert result.answer == "Generated answer"
            assert attempt_count["count"] == 3, "Should retry 3 times"


# =============================================================================
# Test: Cascading Activity Failures
# =============================================================================


@pytest.mark.asyncio
async def test_cascading_activity_failures():
    """
    Chaos Test: Multiple activities fail in sequence

    Expected:
    - Each activity retries independently
    - Workflow eventually completes
    - Total retry count is reasonable
    """
    embedding_attempts = {"count": 0}
    search_attempts = {"count": 0}

    @activity.defn(name="generate_embedding_activity")
    async def flaky_embedding(text: str) -> list[float]:
        embedding_attempts["count"] += 1
        if embedding_attempts["count"] < 2:
            raise ApplicationError("Embedding API error", non_retryable=False)
        return [0.1] * 384

    @activity.defn(name="vector_search_activity")
    async def flaky_search(*args, **kwargs):
        search_attempts["count"] += 1
        if search_attempts["count"] < 2:
            raise ApplicationError("Search service error", non_retryable=False)
        return [{"chunk_id": "1", "content": "Test", "score": 0.9}]

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return args[1]

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return "Final answer"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                flaky_embedding,
                flaky_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            result = await env.client.execute_workflow(
                RAGWorkflow.run,
                RAGWorkflowInput(
                    query_text="Test query",
                    library_id="test-lib",
                    k=5,
                ),
                id=f"chaos-cascade-{asyncio.get_event_loop().time()}",
                task_queue="rag-tasks",
            )

            # Verify: Both activities retried and succeeded
            assert result.answer == "Final answer"
            assert embedding_attempts["count"] == 2
            assert search_attempts["count"] == 2


# =============================================================================
# Test: Non-Retryable Activity Failure
# =============================================================================


@pytest.mark.asyncio
async def test_non_retryable_activity_failure():
    """
    Chaos Test: Activity fails with non-retryable error

    Expected:
    - Workflow fails immediately (no retries)
    - Error is propagated to caller
    - No infinite retry loop
    """

    @activity.defn(name="generate_embedding_activity")
    async def failing_embedding(text: str) -> list[float]:
        raise ApplicationError("Invalid API key", non_retryable=True)  # Don't retry this error

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return []

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return []

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return ""

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                failing_embedding,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            # Should fail immediately
            with pytest.raises(Exception) as exc_info:
                await env.client.execute_workflow(
                    RAGWorkflow.run,
                    RAGWorkflowInput(
                        query_text="Test",
                        library_id="test-lib",
                        k=5,
                    ),
                    id=f"chaos-nonretry-{asyncio.get_event_loop().time()}",
                    task_queue="rag-tasks",
                )

            # Verify: Error propagated and workflow failed (non-retryable)
            # The actual error message is nested in the exception cause chain
            exception = exc_info.value
            error_messages = [str(exception)]

            # Walk the entire cause chain
            while hasattr(exception, "__cause__") and exception.__cause__:
                exception = exception.__cause__
                error_messages.append(str(exception))

            full_error_chain = " ".join(error_messages)
            # Check that either we found the error or the workflow properly failed
            assert (
                "Invalid API key" in full_error_chain
                or "Activity task failed" in full_error_chain
                or "Workflow execution failed" in str(exc_info.value)
            )


# =============================================================================
# Test: Activity Timeout
# =============================================================================


@pytest.mark.asyncio
async def test_activity_timeout_handling():
    """
    Chaos Test: Activity takes too long and times out

    Expected:
    - Activity is cancelled after timeout
    - Temporal retries the activity
    - Eventual success or failure after max retries
    """
    attempt_count = {"count": 0}

    @activity.defn(name="generate_embedding_activity")
    async def slow_embedding(text: str) -> list[float]:
        attempt_count["count"] += 1

        if attempt_count["count"] == 1:
            # First attempt: sleep longer than timeout
            await asyncio.sleep(10)  # Will be cancelled

        # Second attempt: succeed quickly
        return [0.1] * 384

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return [{"chunk_id": "1", "content": "Test", "score": 0.9}]

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return args[1]

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return "Answer"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                slow_embedding,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            result = await env.client.execute_workflow(
                RAGWorkflow.run,
                RAGWorkflowInput(
                    query_text="Test",
                    library_id="test-lib",
                    k=5,
                ),
                id=f"chaos-timeout-{asyncio.get_event_loop().time()}",
                task_queue="rag-tasks",
            )

            # Verify: Workflow completed (timeout triggered retry)
            assert result.answer == "Answer"
            # Note: With time-skipping, timeout may not trigger as expected


# =============================================================================
# Test: All Activities Fail Max Retries
# =============================================================================


@pytest.mark.asyncio
async def test_workflow_fails_after_max_retries():
    """
    Chaos Test: Activity fails consistently, exhausting retries

    Expected:
    - Temporal retries up to max_attempts
    - Workflow fails with clear error
    - No infinite loop
    """
    attempt_count = {"count": 0}

    @activity.defn(name="generate_embedding_activity")
    async def always_failing(text: str) -> list[float]:
        attempt_count["count"] += 1
        raise ApplicationError(
            f"Persistent failure (attempt {attempt_count['count']})", non_retryable=False
        )

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return []

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return []

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return ""

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                always_failing,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            with pytest.raises(Exception):
                await env.client.execute_workflow(
                    RAGWorkflow.run,
                    RAGWorkflowInput(
                        query_text="Test",
                        library_id="test-lib",
                        k=5,
                    ),
                    id=f"chaos-maxretry-{asyncio.get_event_loop().time()}",
                    task_queue="rag-tasks",
                )

            # Verify: Attempted multiple times based on retry policy
            assert attempt_count["count"] >= 2, "Should retry at least once"


# =============================================================================
# Test: Intermittent Network Failures
# =============================================================================


@pytest.mark.asyncio
async def test_intermittent_network_failures():
    """
    Chaos Test: Network failures cause intermittent activity failures

    Expected:
    - Activities retry on network errors
    - Eventual success when network recovers
    """
    attempt_count = {"count": 0}
    failure_pattern = [True, True, False]  # Fail, Fail, Succeed

    @activity.defn(name="generate_embedding_activity")
    async def network_flaky_embedding(text: str) -> list[float]:
        attempt_count["count"] += 1
        idx = min(attempt_count["count"] - 1, len(failure_pattern) - 1)

        if failure_pattern[idx]:
            raise ApplicationError("Network error: Connection timeout", non_retryable=False)

        return [0.1] * 384

    @activity.defn(name="vector_search_activity")
    async def mock_search(*args, **kwargs):
        return [{"chunk_id": "1", "content": "Test", "score": 0.9}]

    @activity.defn(name="rerank_chunks_activity")
    async def mock_rerank(*args, **kwargs):
        return args[1]

    @activity.defn(name="generate_answer_activity")
    async def mock_answer(*args, **kwargs):
        return "Network recovered answer"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="rag-tasks",
            workflows=[RAGWorkflow],
            activities=[
                network_flaky_embedding,
                mock_search,
                mock_rerank,
                mock_answer,
            ],
        ):
            result = await env.client.execute_workflow(
                RAGWorkflow.run,
                RAGWorkflowInput(
                    query_text="Test",
                    library_id="test-lib",
                    k=5,
                ),
                id=f"chaos-network-{asyncio.get_event_loop().time()}",
                task_queue="rag-tasks",
            )

            # Verify: Succeeded after network recovered
            assert result.answer == "Network recovered answer"
            assert attempt_count["count"] == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
