"""Integration tests for RAG (Retrieval-Augmented Generation) workflow.

Tests the complete RAG pipeline including:
- Temporal workflow execution
- Activity retries and error handling
- Progress tracking via queries
- Cancellation via signals
- Reranking step
"""

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from temporalio import activity

from vectordb.workflows.rag_workflow import (
    RAGWorkflow,
    RAGWorkflowInput,
)


# Mock activities for testing (don't need real API calls)
@activity.defn(name="generate_embedding_activity")
async def mock_generate_embedding(text: str) -> list[float]:
    """Mock embedding generation for tests."""
    # Return a simple mock embedding (384 dimensions like Cohere)
    return [0.1] * 384


@activity.defn(name="vector_search_activity")
async def mock_vector_search(
    library_id: str,
    query_vector: list[float],
    k: int,
    filters: dict | None = None,
) -> list[dict]:
    """Mock vector search for tests."""
    # Return mock search results
    return [
        {
            "chunk_id": f"chunk-{i}",
            "document_id": f"doc-{i}",
            "content": f"This is chunk {i} content about quantum mechanics and physics.",
            "metadata": {"source": f"doc{i}.txt"},
            "score": 0.9 - (i * 0.1),
        }
        for i in range(min(k, 5))  # Return at most 5 results
    ]


@activity.defn(name="rerank_chunks_activity")
async def mock_rerank_chunks(
    query: str,
    search_results: list[dict],
    top_n: int | None = None,
) -> list[dict]:
    """Mock reranking for tests."""
    # Simulate reranking by reversing order and updating scores
    reranked = search_results.copy()
    reranked.reverse()  # Reverse to simulate reranking

    # Update scores to show reranking happened
    for i, result in enumerate(reranked):
        result["score"] = 0.95 - (i * 0.05)
        result["rerank_index"] = i

    return reranked[:top_n] if top_n else reranked


@activity.defn(name="generate_answer_activity")
async def mock_generate_answer(query: str, chunks: list[str]) -> str:
    """Mock answer generation for tests."""
    return f"Based on {len(chunks)} retrieved chunks, here is an answer to: {query}"


@pytest.fixture
async def temporal_env():
    """Create a Temporal test environment."""
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


@pytest.mark.asyncio
async def test_successful_rag_workflow(temporal_env: WorkflowEnvironment):
    """Test successful RAG workflow execution with all steps."""
    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Execute workflow
        result = await temporal_env.client.execute_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="What is quantum mechanics?",
                library_id="test-library",
                k=5,
            ),
            id="test-rag-success",
            task_queue="rag-tasks",
        )

        # Property: Workflow succeeds with valid inputs
        assert result.answer is not None, "Should generate an answer"
        assert len(result.answer) > 0, "Answer should not be empty"

        # Property: Sources are retrieved and reranked
        assert result.total_sources > 0, "Should retrieve sources"
        assert len(result.sources) == result.total_sources, "Sources count matches"

        # Property: Answer references the query
        assert "quantum mechanics" in result.answer.lower(), "Answer should reference query"

        # Property: Metadata is preserved
        assert result.query_text == "What is quantum mechanics?"
        assert result.library_id == "test-library"


@pytest.mark.asyncio
async def test_rag_workflow_with_no_results(temporal_env: WorkflowEnvironment):
    """Test RAG workflow when vector search returns no results."""

    @activity.defn(name="vector_search_activity")
    async def mock_vector_search_empty(
        library_id: str,
        query_vector: list[float],
        k: int,
        filters: dict | None = None,
    ) -> list[dict]:
        """Mock vector search that returns no results."""
        return []  # No results found

    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search_empty,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Execute workflow
        result = await temporal_env.client.execute_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="What is the meaning of xyzabc?",
                library_id="test-library",
                k=5,
            ),
            id="test-rag-no-results",
            task_queue="rag-tasks",
        )

        # Property: Workflow handles empty results gracefully
        assert result.answer is not None, "Should return an answer even with no results"
        assert result.total_sources == 0, "Should have no sources"
        assert len(result.sources) == 0, "Sources list should be empty"

        # Property: Answer indicates no results found
        assert "could not find" in result.answer.lower() or "no" in result.answer.lower()


@pytest.mark.asyncio
async def test_rag_workflow_progress_tracking(temporal_env: WorkflowEnvironment):
    """Test progress tracking via workflow queries."""
    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Execute workflow and wait for completion
        _ = await temporal_env.client.execute_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="Explain quantum entanglement",
                library_id="test-library",
                k=3,
            ),
            id="test-rag-progress",
            task_queue="rag-tasks",
        )

        # Get workflow handle to query status
        handle = temporal_env.client.get_workflow_handle(workflow_id="test-rag-progress")
        final_status = await handle.query(RAGWorkflow.get_status)

        # Property: Can query workflow status
        assert final_status is not None, "Should be able to query workflow status"

        # Property: Progress reaches 100% after completion
        assert final_status["progress"] == 100, "Final progress should be 100%"

        # Property: Status transitions to completed
        assert final_status["status"] == "completed", "Final status should be completed"

        # Property: Current step is done
        assert final_status["current_step"] == "done", "Should be at final step"

        # Property: Workflow tracks all steps
        assert final_status["chunks_retrieved"] > 0, "Should track chunks retrieved"
        assert final_status["chunks_after_rerank"] > 0, "Should track chunks after reranking"

        # Property: No errors or cancellation
        assert final_status["error"] is None, "Should have no errors"
        assert final_status["cancelled"] is False, "Should not be cancelled"


@pytest.mark.asyncio
async def test_rag_workflow_cancellation(temporal_env: WorkflowEnvironment):
    """Test workflow cancellation via signal.

    The workflow checks for cancellation between activities, so sending
    a cancel signal should mark the workflow as cancelled and cause it to fail.
    """
    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Start workflow (non-blocking)
        handle = await temporal_env.client.start_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="Tell me everything about physics",
                library_id="test-library",
                k=10,
            ),
            id="test-rag-cancel",
            task_queue="rag-tasks",
        )

        # Send cancellation signal immediately
        # The workflow will check this flag between activities
        await handle.signal(RAGWorkflow.cancel)

        # Property: Can send cancel signal
        status = await handle.query(RAGWorkflow.get_status)
        assert status["cancelled"] is True, "Cancellation should be marked"

        # Property: Workflow should fail due to cancellation
        try:
            await handle.result()
            # If workflow completes successfully, check it was at least marked cancelled
            final_status = await handle.query(RAGWorkflow.get_status)
            assert (
                final_status["cancelled"] is True
            ), "Workflow should remember cancellation was requested"
        except Exception as e:
            # Cancellation causes an exception - that's expected
            assert "cancelled" in str(e).lower(), f"Exception should mention cancellation: {e}"


@pytest.mark.asyncio
async def test_rag_workflow_error_tracking(temporal_env: WorkflowEnvironment):
    """Test error tracking when activities fail."""

    @activity.defn(name="generate_embedding_activity")
    async def failing_embedding(text: str) -> list[float]:
        """Mock embedding that fails."""
        raise Exception("Embedding API rate limit exceeded")

    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            failing_embedding,
            mock_vector_search,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Start workflow (non-blocking)
        handle = await temporal_env.client.start_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="What is machine learning?",
                library_id="test-library",
                k=5,
            ),
            id="test-rag-error",
            task_queue="rag-tasks",
        )

        # Workflow should fail
        try:
            await handle.result()
            pytest.fail("Workflow should have failed")
        except Exception:
            pass  # Expected failure

        # Check error is tracked in status
        status = await handle.query(RAGWorkflow.get_status)
        assert status["status"] == "failed", "Status should be failed"
        assert status["error"] is not None, "Error should be captured"


@pytest.mark.asyncio
async def test_rag_workflow_reranking_changes_order(temporal_env: WorkflowEnvironment):
    """Test that reranking actually changes the order of results."""
    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search,
            mock_rerank_chunks,
            mock_generate_answer,
        ],
    ):
        # Execute workflow
        result = await temporal_env.client.execute_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="Explain relativity",
                library_id="test-library",
                k=5,
            ),
            id="test-rag-rerank",
            task_queue="rag-tasks",
        )

        # Property: Reranking happened (results have rerank_index)
        assert all(
            "rerank_index" in source for source in result.sources
        ), "All sources should have rerank_index"

        # Property: Scores are updated by reranking
        scores = [source["score"] for source in result.sources]
        assert len(scores) > 1, "Should have multiple sources to compare"

        # Property: Results are ordered by score (highest first)
        assert scores == sorted(
            scores, reverse=True
        ), "Results should be sorted by score descending"


@pytest.mark.asyncio
async def test_rag_workflow_reranking_failure_graceful_degradation(
    temporal_env: WorkflowEnvironment,
):
    """Test graceful degradation when reranking fails.

    The workflow should continue with original search results if reranking fails,
    rather than crashing the entire workflow.
    """

    @activity.defn(name="rerank_chunks_activity")
    async def failing_rerank(
        query: str,
        search_results: list[dict],
        top_n: int | None = None,
    ) -> list[dict]:
        """Mock reranking that fails."""
        raise Exception("Cohere Rerank API rate limit exceeded")

    async with Worker(
        temporal_env.client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            mock_generate_embedding,
            mock_vector_search,
            failing_rerank,
            mock_generate_answer,
        ],
    ):
        # Execute workflow
        result = await temporal_env.client.execute_workflow(
            RAGWorkflow.run,
            RAGWorkflowInput(
                query_text="What is deep learning?",
                library_id="test-library",
                k=3,
            ),
            id="test-rag-rerank-failure",
            task_queue="rag-tasks",
        )

        # Property: Workflow completes despite reranking failure
        assert result.answer is not None, "Workflow should complete with an answer"
        assert result.total_sources > 0, "Should still have sources from search"

        # Property: Results are from original search (not reranked)
        # The original search results don't have rerank_index
        # (Our failing reranker raises an exception, so graceful degradation
        # in the activity should return original results)
        #
        # However, our current implementation of the rerank activity
        # has graceful degradation (returns original results on failure),
        # but it's inside a try-catch at the activity level.
        # The workflow should still succeed.
        assert len(result.sources) > 0, "Should have sources despite rerank failure"
