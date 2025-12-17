"""Temporal activities for RAG workflow.

Activities are the building blocks of Temporal workflows. Each activity
represents a single unit of work that can be retried independently.

Design principles:
- Activities use simple, serializable types (str, int, list, dict)
- Activities are idempotent where possible
- Activities have clear error handling
- Activities can be retried automatically by Temporal on failures
- Activities use the VectorDB SDK to interact with the cluster via API
"""

import logging
import os
from typing import Any, List

from temporalio import activity
from vectordb_sdk import VectorDBClient

from ..services.embedding_service import EmbeddingService
from ..services.llm_service import LLMService

logger = logging.getLogger(__name__)


@activity.defn(name="generate_embedding_activity")
async def generate_embedding_activity(text: str) -> List[float]:
    """Generate embedding for text using Cohere API.

    This activity wraps the EmbeddingService and can be retried
    automatically by Temporal if the Cohere API fails.

    Args:
        text: Text to generate embedding for

    Returns:
        List of floats representing the embedding vector

    Raises:
        Exception: If embedding generation fails after retries

    Temporal Configuration:
        - Retry on API failures (automatic)
        - Timeout: 30 seconds (configured in workflow)
        - Can handle rate limits with exponential backoff
    """
    activity.logger.info(f"Generating embedding for text (length: {len(text)} chars)")

    try:
        # Initialize embedding service
        embedding_service = EmbeddingService()

        # Generate embedding
        embedding = await embedding_service.generate_embedding(text)

        activity.logger.info(f"Successfully generated embedding: dimension={len(embedding)}")

        return embedding

    except Exception as e:
        activity.logger.error(f"Failed to generate embedding: {e}")
        raise


@activity.defn(name="vector_search_activity")
async def vector_search_activity(
    library_id: str,
    query_vector: List[float],
    k: int,
    filters: dict[str, Any] | None = None,
) -> List[dict[str, Any]]:
    """Perform k-NN vector search in a library via VectorDB API.

    This activity uses the VectorDB SDK to perform vector similarity search.
    The SDK automatically handles Raft leader discovery and failover.

    It's idempotent - calling it multiple times with the same parameters
    returns the same results.

    Args:
        library_id: Library to search in
        query_vector: Query vector for similarity search
        k: Number of results to return
        filters: Optional metadata filters

    Returns:
        List of search results (chunks with scores) as dictionaries

    Raises:
        Exception: If search fails

    Temporal Configuration:
        - Idempotent: Safe to retry
        - Timeout: 10 seconds (configured in workflow)
        - Uses VectorDB API for cluster-aware operations
    """
    activity.logger.info(f"Performing vector search in library {library_id} with k={k}")

    try:
        # Get VectorDB URL from environment (supports Raft cluster)
        vectordb_url = os.environ.get("VECTORDB_API_URL", "http://localhost:8000")

        # Use SDK to perform search via API
        async with VectorDBClient(vectordb_url, timeout=30.0) as client:
            search_response = await client.search(
                library_id=library_id,
                query_vector=query_vector,
                k=k,
                filters=filters or {},
                include_vectors=False,  # Don't include vectors in response (save space)
            )

        # Extract results from response
        results: List[dict[str, Any]] = search_response.get("results", [])

        activity.logger.info(f"Vector search completed: found {len(results)} results")

        return results

    except Exception as e:
        activity.logger.error(f"Vector search failed: {e}")
        raise


@activity.defn(name="generate_answer_activity")
async def generate_answer_activity(query: str, chunks: List[str]) -> str:
    """Generate answer using configured LLM API.

    This activity wraps the LLMService and can be retried
    automatically by Temporal if the LLM API fails.

    Works with any LLM provider: Anthropic, OpenAI, AWS Bedrock, local models, etc.

    Args:
        query: User's question
        chunks: List of relevant text chunks from vector search

    Returns:
        Generated answer as a string

    Raises:
        Exception: If answer generation fails after retries

    Temporal Configuration:
        - Retry on API failures (automatic)
        - Timeout: 60 seconds (configured in workflow)
        - Exponential backoff for transient failures
    """
    activity.logger.info(
        f"Generating answer for query (length: {len(query)} chars) " f"with {len(chunks)} chunks"
    )

    try:
        # Initialize LLM service
        llm_service = LLMService()

        # Generate answer
        answer = await llm_service.generate_answer(query, chunks)

        # Clean up
        await llm_service.close()

        activity.logger.info(f"Successfully generated answer: length={len(answer)} chars")

        return answer

    except Exception as e:
        activity.logger.error(f"Failed to generate answer: {e}")
        raise


@activity.defn(name="rerank_chunks_activity")
async def rerank_chunks_activity(
    query: str,
    search_results: List[dict[str, Any]],
    top_n: int | None = None,
) -> List[dict[str, Any]]:
    """Rerank search results using Cohere Rerank API.

    This activity improves search quality by using cross-attention between
    the query and retrieved chunks, going beyond simple vector similarity.

    Args:
        query: User's original query text
        search_results: Search results from vector search
        top_n: Number of top results to keep after reranking

    Returns:
        Reranked list of search results with updated scores

    Raises:
        Exception: If reranking fails after retries

    Temporal Configuration:
        - Retry on API failures (automatic)
        - Timeout: 20 seconds (configured in workflow)
        - Graceful degradation: Returns original results if API unavailable
    """
    activity.logger.info(f"Reranking {len(search_results)} results for query: '{query[:50]}...'")

    try:
        # Initialize rerank service
        from ..services.rerank_service import RerankService

        rerank_service = RerankService()

        # Rerank the results
        reranked_results = await rerank_service.rerank(
            query=query,
            documents=search_results,
            top_n=top_n,
        )

        # Clean up
        await rerank_service.close()

        activity.logger.info(f"Reranking complete: returned {len(reranked_results)} results")

        return reranked_results

    except Exception as e:
        activity.logger.error(f"Reranking failed: {e}")
        # Graceful degradation: return original results
        activity.logger.warning("Returning original search results without reranking")
        return search_results


__all__ = [
    "generate_embedding_activity",
    "vector_search_activity",
    "rerank_chunks_activity",
    "generate_answer_activity",
]
