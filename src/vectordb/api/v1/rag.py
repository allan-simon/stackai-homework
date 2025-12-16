"""RAG (Retrieval-Augmented Generation) API endpoints.

This module provides endpoints for durable RAG queries using Temporal workflows.
All error handling is done via global exception handlers registered in main.py.
"""

import logging
import uuid
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, status
from temporalio.client import Client

from ...domain.schemas.rag import RAGRequest, RAGResponse, RAGSource
from ...workflows.rag_workflow import RAGWorkflow, RAGWorkflowInput

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/libraries", tags=["rag"])


def get_temporal_client(request: Request) -> Client:
    """Get application-scoped Temporal client singleton.

    The Temporal client is created once at application startup and
    stored in app.state to be shared across all requests.
    """
    return cast(Client, request.app.state.temporal_client)


@router.post(
    "/{library_id}/rag",
    response_model=RAGResponse,
    status_code=status.HTTP_200_OK,
    summary="RAG query with durable execution",
    description=(
        "Perform a RAG (Retrieval-Augmented Generation) query using Temporal workflow. "
        "This endpoint generates an embedding from your text, searches the vector database, "
        "and uses a configurable LLM API to generate a natural language answer. "
        "The workflow is durable and survives server crashes."
    ),
)
async def rag_query(
    library_id: str,
    rag_request: RAGRequest,
    temporal_client: Annotated[Client, Depends(get_temporal_client)],
) -> RAGResponse:
    """Execute a RAG query with durable Temporal workflow.

    This endpoint orchestrates the full RAG pipeline:
    1. Generate embedding from query text (Cohere API)
    2. Search vector database for relevant chunks
    3. Generate answer using configurable LLM API

    The workflow is durable - it survives API failures and server crashes,
    with automatic retry and observable progress via Temporal UI.

    Args:
        library_id: Library to search in
        rag_request: RAG request with query text and parameters
        temporal_client: Temporal client (injected)

    Returns:
        RAGResponse with generated answer, sources, and workflow tracking

    Example:
        >>> POST /api/v1/libraries/{lib_id}/rag
        >>> {
        ...     "query_text": "What are the principles of quantum mechanics?",
        ...     "k": 5,
        ...     "filters": {"category": "science"}
        ... }
    """
    logger.info(
        f"RAG query: library={library_id}, "
        f"query='{rag_request.query_text[:50]}...', "
        f"k={rag_request.k}"
    )

    # Generate unique workflow ID for tracking
    workflow_id = f"rag-{library_id}-{uuid.uuid4().hex[:8]}"

    # Prepare workflow input
    workflow_input = RAGWorkflowInput(
        query_text=rag_request.query_text,
        library_id=library_id,
        k=rag_request.k,
        filters=rag_request.filters,
    )

    logger.info(f"Starting Temporal workflow: {workflow_id}")

    try:
        # Execute workflow and wait for result
        # This is synchronous - the endpoint waits for the workflow to complete
        result = await temporal_client.execute_workflow(
            RAGWorkflow.run,
            workflow_input,
            id=workflow_id,
            task_queue="rag-tasks",
        )

        logger.info(f"Workflow completed successfully: {workflow_id}")

        # Convert workflow output to API response
        sources = [
            RAGSource(
                chunk_id=source["chunk_id"],
                document_id=source["document_id"],
                content=source["content"],
                metadata=source["metadata"],
                score=source["score"],
            )
            for source in result.sources
        ]

        return RAGResponse(
            answer=result.answer,
            sources=sources,
            query_text=result.query_text,
            library_id=result.library_id,
            workflow_id=workflow_id,
            workflow_run_id=workflow_id,  # Simplified for now
            total_sources=result.total_sources,
        )

    except Exception as e:
        logger.error(f"RAG workflow failed: {e}", exc_info=True)
        # Let the global exception handler deal with it
        raise


__all__ = ["router"]
