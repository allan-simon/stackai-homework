"""Reranking service using Cohere Rerank API.

Reranking improves search quality by scoring retrieved chunks based on
their relevance to the original query text (not just embedding similarity).

Benefits of reranking:
- Better relevance: Uses cross-attention between query and documents
- Semantic understanding: Goes beyond vector similarity
- Improved answer quality: LLM gets more relevant context

Design:
- Uses Cohere Rerank API (state-of-the-art reranker)
- Falls back gracefully if API unavailable
- Configurable top_n for cost control
- Circuit breaker protection against Cohere API failures
"""

import logging
from typing import Any, List

import cohere

from vectordb.config import settings
from vectordb.resilience.circuit_breaker_custom import CircuitBreaker

logger = logging.getLogger(__name__)


class RerankService:
    """Service for reranking search results using Cohere Rerank API.

    Example:
        >>> service = RerankService()
        >>> reranked = await service.rerank(
        ...     query="What is quantum mechanics?",
        ...     documents=["doc1 text", "doc2 text", "doc3 text"],
        ...     top_n=5
        ... )
    """

    def __init__(self) -> None:
        """Initialize reranking service with Cohere client."""
        self.client = cohere.AsyncClient(settings.cohere_api_key)
        self.model = "rerank-english-v3.0"  # Latest Cohere rerank model

        # Initialize circuit breaker for Cohere Rerank API protection
        self._circuit_breaker = CircuitBreaker(
            name="cohere_rerank",
            failure_threshold=5,  # Open circuit after 5 consecutive failures
            reset_timeout=30,  # Wait 30s before trying half_open
            success_threshold=2,  # Need 2 successes in half_open to close
        )

        logger.info("RerankService initialized with Cohere API and circuit breaker")

    async def rerank(
        self,
        query: str,
        documents: List[dict[str, Any]],
        top_n: int | None = None,
    ) -> List[dict[str, Any]]:
        """Rerank documents by relevance to query.

        Protected by circuit breaker to prevent cascading failures when Cohere API is down.
        Falls back gracefully to original document order if reranking fails.

        Args:
            query: User's query text
            documents: List of documents with 'content' field and metadata
            top_n: Number of top results to return (None = return all)

        Returns:
            Reranked list of documents with updated scores

        Raises:
            Exception: If Cohere API fails (falls back to original order)

        The returned documents include:
        - Original fields (content, chunk_id, document_id, metadata)
        - Updated 'score' field (relevance score from reranker)
        - Added 'rerank_index' field (original position before reranking)
        """
        if not documents:
            logger.warning("No documents to rerank")
            return []

        logger.info(f"Reranking {len(documents)} documents with query: '{query[:50]}...'")

        @self._circuit_breaker.protect
        async def _call_cohere_rerank() -> List[dict[str, Any]]:
            # Extract text content for reranking
            texts = [doc["content"] for doc in documents]

            # Call Cohere Rerank API
            response = self.client.rerank(
                model=self.model,
                query=query,
                documents=texts,
                top_n=top_n or len(documents),
                return_documents=False,  # We already have the documents
            )

            # Await the response (AsyncClient returns awaitable)
            results = await response

            # Map reranked results back to original documents
            reranked_docs = []
            for result in results.results:
                # Get original document
                original_doc = documents[result.index].copy()

                # Update with rerank score
                original_doc["score"] = result.relevance_score
                original_doc["rerank_index"] = result.index

                reranked_docs.append(original_doc)

            logger.info(f"Reranking complete: returned {len(reranked_docs)} documents")
            return reranked_docs

        try:
            return await _call_cohere_rerank()
        except Exception as e:
            logger.error(f"Reranking failed: {e}")
            # On failure, return original documents (graceful degradation)
            logger.warning("Falling back to original document order")
            return documents

    async def close(self) -> None:
        """Close the Cohere client connection."""
        if hasattr(self.client, "close"):
            close_method = getattr(self.client, "close")
            await close_method()


__all__ = ["RerankService"]
