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

    This workflow orchestrates three activities:
    1. Generate embedding from query text (Cohere API)
    2. Perform vector search to retrieve relevant chunks
    3. Generate answer using LLM (AWS Bedrock)

    Each activity has:
    - Configurable timeout
    - Automatic retry on failures
    - Exponential backoff for transient errors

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
            3. Generate answer (60s timeout, retry on failure)

        Raises:
            Exception: If any activity fails after retries
        """
        workflow.logger.info(
            f"Starting RAG workflow: query='{input.query_text[:50]}...', "
            f"library={input.library_id}, k={input.k}"
        )

        # Define retry policy for API calls (Cohere, AWS Bedrock)
        api_retry_policy = RetryPolicy(
            initial_interval=timedelta(seconds=1),
            maximum_interval=timedelta(seconds=30),
            backoff_coefficient=2.0,
            maximum_attempts=5,  # Retry up to 5 times
        )

        # Step 1: Generate embedding from query text
        workflow.logger.info("Step 1/3: Generating embedding from query text")
        try:
            query_embedding = await workflow.execute_activity(
                generate_embedding_activity,
                input.query_text,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=api_retry_policy,
            )
            workflow.logger.info(f"Embedding generated: dimension={len(query_embedding)}")
        except Exception as e:
            workflow.logger.error(f"Failed to generate embedding: {e}")
            raise

        # Step 2: Perform vector search to retrieve relevant chunks
        workflow.logger.info("Step 2/3: Performing vector search")
        try:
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
        except Exception as e:
            workflow.logger.error(f"Vector search failed: {e}")
            raise

        # Step 3: Generate answer using LLM
        workflow.logger.info("Step 3/3: Generating answer using LLM")

        # Extract text chunks from search results
        chunks = [result["content"] for result in search_results]

        if not chunks:
            # No relevant chunks found
            workflow.logger.warning("No relevant chunks found for query")
            return RAGWorkflowOutput(
                answer="I could not find any relevant information to answer your question.",
                sources=[],
                query_text=input.query_text,
                library_id=input.library_id,
                total_sources=0,
            )

        try:
            answer = await workflow.execute_activity(
                generate_answer_activity,
                args=[input.query_text, chunks],
                start_to_close_timeout=timedelta(seconds=60),
                retry_policy=api_retry_policy,
            )
            workflow.logger.info(f"Answer generated: length={len(answer)} chars")
        except Exception as e:
            workflow.logger.error(f"Failed to generate answer: {e}")
            raise

        # Return workflow result
        workflow.logger.info("RAG workflow completed successfully")
        return RAGWorkflowOutput(
            answer=answer,
            sources=search_results,
            query_text=input.query_text,
            library_id=input.library_id,
            total_sources=len(search_results),
        )


__all__ = ["RAGWorkflow", "RAGWorkflowInput", "RAGWorkflowOutput"]
