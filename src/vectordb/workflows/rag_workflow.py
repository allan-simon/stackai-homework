"""RAG (Retrieval-Augmented Generation) workflow using Temporal.

This workflow demonstrates durable execution for the complete RAG pipeline:
Text Query → Embedding Generation → Vector Search → Answer Generation

Benefits of Temporal for RAG:
- Survives server crashes (durable execution)
- Automatic retry on API failures (Cohere, AWS Bedrock)
- Observable progress via Temporal UI
- Configurable timeouts and retry policies
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, List

from temporalio import workflow
from temporalio.common import RetryPolicy

# Import activity type hints (for better IDE support)
with workflow.unsafe.imports_passed_through():
    from .activities import (
        generate_answer_activity,
        generate_embedding_activity,
        vector_search_activity,
    )

logger = logging.getLogger(__name__)


@dataclass
class RAGWorkflowInput:
    """Input for RAG workflow.

    Uses dataclass for clean serialization by Temporal.
    """

    query_text: str
    library_id: str
    k: int = 10
    filters: dict[str, Any] | None = None


@dataclass
class RAGWorkflowOutput:
    """Output from RAG workflow.

    Contains the generated answer and supporting information.
    """

    answer: str
    sources: List[dict[str, Any]]
    query_text: str
    library_id: str
    total_sources: int


@workflow.defn(name="RAGWorkflow")
class RAGWorkflow:
    """Durable RAG workflow with automatic retry and crash recovery.

    This workflow orchestrates four activities:
    1. Generate embedding from query text (Cohere API)
    2. Perform vector search to retrieve relevant chunks
    3. Rerank chunks for better relevance (Cohere Rerank API)
    4. Generate answer using LLM (AWS Bedrock)

    Each activity has:
    - Configurable timeout
    - Automatic retry on failures
    - Exponential backoff for transient errors

    Progress tracking:
    - Query workflow status during execution
    - Observable progress via Temporal UI
    - Cancellation via signals

    Example:
        >>> # Start workflow via Temporal client
        >>> result = await client.execute_workflow(
        ...     RAGWorkflow.run,
        ...     RAGWorkflowInput(
        ...         query_text="What is quantum mechanics?",
        ...         library_id="lib-123",
        ...         k=5
        ...     ),
        ...     id="rag-workflow-1",
        ...     task_queue="rag-tasks"
        ... )
    """

    def __init__(self) -> None:
        """Initialize workflow with progress tracking state."""
        self._status = "initializing"
        self._current_step = "starting"
        self._progress = 0  # 0-100
        self._chunks_retrieved = 0
        self._chunks_after_rerank = 0
        self._error: str | None = None
        self._cancelled = False

    @workflow.run
    async def run(self, input: RAGWorkflowInput) -> RAGWorkflowOutput:
        """Execute the RAG workflow.

        Args:
            input: Workflow input with query, library, and parameters

        Returns:
            RAGWorkflowOutput with generated answer and sources

        Workflow Steps:
            1. Generate embedding (30s timeout, retry on failure)
            2. Vector search (10s timeout, idempotent)
            3. Rerank chunks (20s timeout, retry on failure)
            4. Generate answer (60s timeout, retry on failure)

        Raises:
            Exception: If any activity fails after retries
        """
        workflow.logger.info(
            f"Starting RAG workflow: query='{input.query_text[:50]}...', "
            f"library={input.library_id}, k={input.k}"
        )

        self._status = "running"

        try:
            # Define retry policy for API calls (Cohere, AWS Bedrock)
            api_retry_policy = RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(seconds=30),
                backoff_coefficient=2.0,
                maximum_attempts=5,  # Retry up to 5 times
            )

            # Step 1: Generate embedding from query text
            self._current_step = "generating_embedding"
            self._progress = 10
            workflow.logger.info("Step 1/4: Generating embedding from query text")

            # Check for cancellation
            if self._cancelled:
                workflow.logger.info("Workflow cancelled by user")
                self._status = "cancelled"
                raise Exception("Workflow cancelled by user")

            query_embedding = await workflow.execute_activity(
                generate_embedding_activity,
                input.query_text,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=api_retry_policy,
            )
            workflow.logger.info(f"Embedding generated: dimension={len(query_embedding)}")
            self._progress = 25

            # Step 2: Perform vector search to retrieve relevant chunks
            self._current_step = "vector_search"
            self._progress = 30
            workflow.logger.info("Step 2/4: Performing vector search")

            # Check for cancellation
            if self._cancelled:
                workflow.logger.info("Workflow cancelled by user")
                self._status = "cancelled"
                raise Exception("Workflow cancelled by user")

            search_results = await workflow.execute_activity(
                vector_search_activity,
                args=[
                    input.library_id,
                    query_embedding,
                    input.k,
                    input.filters,
                ],
                start_to_close_timeout=timedelta(seconds=10),
                # Vector search is idempotent, so fewer retries needed
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            workflow.logger.info(f"Vector search completed: found {len(search_results)} results")
            self._chunks_retrieved = len(search_results)
            self._progress = 50

            if not search_results:
                # No relevant chunks found
                workflow.logger.warning("No relevant chunks found for query")
                self._status = "completed"
                self._progress = 100
                return RAGWorkflowOutput(
                    answer="I could not find any relevant information to answer your question.",
                    sources=[],
                    query_text=input.query_text,
                    library_id=input.library_id,
                    total_sources=0,
                )

            # Step 3: Rerank chunks for better relevance
            self._current_step = "reranking"
            self._progress = 55
            workflow.logger.info("Step 3/4: Reranking chunks")

            # Check for cancellation
            if self._cancelled:
                workflow.logger.info("Workflow cancelled by user")
                self._status = "cancelled"
                raise Exception("Workflow cancelled by user")

            from .activities import rerank_chunks_activity

            reranked_results = await workflow.execute_activity(
                rerank_chunks_activity,
                args=[
                    input.query_text,
                    search_results,
                    min(input.k, len(search_results)),  # Keep top k after reranking
                ],
                start_to_close_timeout=timedelta(seconds=20),
                retry_policy=api_retry_policy,
            )
            workflow.logger.info(f"Reranking completed: {len(reranked_results)} chunks")
            self._chunks_after_rerank = len(reranked_results)
            self._progress = 70

            # Step 4: Generate answer using LLM
            self._current_step = "generating_answer"
            self._progress = 75
            workflow.logger.info("Step 4/4: Generating answer using LLM")

            # Check for cancellation
            if self._cancelled:
                workflow.logger.info("Workflow cancelled by user")
                self._status = "cancelled"
                raise Exception("Workflow cancelled by user")

            # Extract text chunks from reranked results
            chunks = [result["content"] for result in reranked_results]

            answer = await workflow.execute_activity(
                generate_answer_activity,
                args=[input.query_text, chunks],
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=api_retry_policy,
            )
            workflow.logger.info(f"Answer generated: length={len(answer)} chars")
            self._progress = 100
            self._status = "completed"
            self._current_step = "done"

            # Return workflow result
            workflow.logger.info("RAG workflow completed successfully")
            return RAGWorkflowOutput(
                answer=answer,
                sources=reranked_results,  # Use reranked results
                query_text=input.query_text,
                library_id=input.library_id,
                total_sources=len(reranked_results),
            )

        except Exception as e:
            workflow.logger.error(f"RAG workflow failed: {e}")
            self._status = "failed"
            self._error = str(e)
            raise

    @workflow.query
    def get_status(self) -> dict:
        """Query to get current workflow status (called via API or Temporal UI).

        Returns:
            Dictionary with current status, progress, and metrics

        Example:
            >>> # From API or during workflow execution
            >>> status = await workflow_handle.query(RAGWorkflow.get_status)
            >>> print(f"Progress: {status['progress']}%")
        """
        return {
            "status": self._status,
            "current_step": self._current_step,
            "progress": self._progress,
            "chunks_retrieved": self._chunks_retrieved,
            "chunks_after_rerank": self._chunks_after_rerank,
            "error": self._error,
            "cancelled": self._cancelled,
        }

    @workflow.signal
    def cancel(self) -> None:
        """Signal to cancel the workflow (called via API).

        The cancellation is cooperative - the workflow checks the flag
        between activities and stops gracefully.

        Example:
            >>> # From API or Temporal UI
            >>> await workflow_handle.signal(RAGWorkflow.cancel)
        """
        workflow.logger.info("Cancellation requested")
        self._cancelled = True


__all__ = ["RAGWorkflow", "RAGWorkflowInput", "RAGWorkflowOutput"]
