"""Embedding generation service using Cohere API.

This service is designed to be isolated and extractable to a separate microservice.
It encapsulates all embedding generation logic and can be easily replaced with
different providers or deployed independently.

Design considerations for future extraction:
- No dependencies on other vectordb services (only config)
- Async interface for scalability
- Clear error handling and retry logic
- Can be deployed as a separate service with minimal changes
- Circuit breaker protection against Cohere API failures
"""

import logging
from typing import List, cast

from cohere import AsyncClient
from cohere.types.embed_response import EmbeddingsFloatsEmbedResponse

from ..config import settings
from ..resilience.circuit_breaker_custom import CircuitBreaker

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Service for generating embeddings via external API (Cohere).

    This service is intentionally isolated to facilitate future extraction
    to a separate microservice. It has no dependencies on other vectordb
    components beyond configuration.

    Future extraction path:
    1. Deploy this service independently
    2. Add REST API wrapper around generate_embedding()
    3. Update vectordb to call HTTP endpoint instead of direct method call
    4. Scale embedding service independently from vector search
    """

    def __init__(self, api_key: str | None = None):
        """Initialize the embedding service.

        Args:
            api_key: Cohere API key. If None, uses settings.cohere_api_key
        """
        self._api_key = api_key or settings.cohere_api_key
        self._client = AsyncClient(api_key=self._api_key)

        # Initialize circuit breaker for Cohere API protection
        self._circuit_breaker = CircuitBreaker(
            name="cohere_embedding",
            failure_threshold=5,  # Open circuit after 5 consecutive failures
            reset_timeout=30,  # Wait 30s before trying half_open
            success_threshold=2,  # Need 2 successes in half_open to close
        )

        logger.info("EmbeddingService initialized with Cohere API and circuit breaker")

    async def generate_embedding(
        self, text: str, model: str = "embed-english-v3.0", input_type: str = "search_query"
    ) -> List[float]:
        """Generate embedding for a single text query.

        This method calls the Cohere API to convert text into a dense vector
        representation suitable for semantic search.

        Protected by circuit breaker to prevent cascading failures when Cohere API is down.

        Args:
            text: Text to generate embedding for
            model: Cohere embedding model to use (default: embed-english-v3.0)
            input_type: Type of input text (search_query, search_document, classification, clustering)

        Returns:
            List of floats representing the embedding vector

        Raises:
            ValueError: If text is empty or API key is invalid
            Exception: If Cohere API call fails
            CircuitBreakerError: If circuit breaker is open

        Example:
            >>> service = EmbeddingService()
            >>> embedding = await service.generate_embedding("quantum mechanics")
            >>> len(embedding)
            1024  # embed-english-v3.0 dimension
        """
        if not text or not text.strip():
            raise ValueError("Text cannot be empty")

        # BUG 2: Circuit breaker protection removed - will hammer API on failures
        async def _call_cohere_api() -> list[float]:
            logger.debug(f"Generating embedding for text (length: {len(text)} chars)")

            response = await self._client.embed(texts=[text], model=model, input_type=input_type)

            # Cast to correct response type (we're using default embedding_types)
            typed_response = cast(EmbeddingsFloatsEmbedResponse, response)

            # Extract the first (and only) embedding
            embedding: list[float] = typed_response.embeddings[0]

            logger.info(
                f"Generated embedding successfully: dimension={len(embedding)}, model={model}"
            )

            return embedding

        try:
            return await _call_cohere_api()
        except Exception as e:
            logger.error(f"Cohere API error: {e}")
            raise Exception(f"Failed to generate embedding via Cohere API: {e}") from e

    async def generate_embeddings_batch(
        self,
        texts: List[str],
        model: str = "embed-english-v3.0",
        input_type: str = "search_document",
    ) -> List[List[float]]:
        """Generate embeddings for multiple texts in a batch.

        More efficient than calling generate_embedding() multiple times.
        Useful for indexing documents.

        Protected by circuit breaker to prevent cascading failures when Cohere API is down.

        Args:
            texts: List of texts to generate embeddings for
            model: Cohere embedding model to use
            input_type: Type of input text

        Returns:
            List of embedding vectors, one per input text

        Raises:
            ValueError: If texts list is empty
            Exception: If Cohere API call fails
            CircuitBreakerError: If circuit breaker is open

        Example:
            >>> service = EmbeddingService()
            >>> texts = ["quantum mechanics", "machine learning", "python programming"]
            >>> embeddings = await service.generate_embeddings_batch(texts)
            >>> len(embeddings)
            3
        """
        if not texts:
            raise ValueError("Texts list cannot be empty")

        # BUG 2: Circuit breaker protection removed from batch endpoint too
        async def _call_cohere_api() -> list[list[float]]:
            logger.debug(f"Generating embeddings for {len(texts)} texts in batch")

            response = await self._client.embed(texts=texts, model=model, input_type=input_type)

            # Cast to correct response type (we're using default embedding_types)
            typed_response = cast(EmbeddingsFloatsEmbedResponse, response)

            embeddings: list[list[float]] = typed_response.embeddings

            logger.info(
                f"Generated {len(embeddings)} embeddings successfully: "
                f"dimension={len(embeddings[0]) if embeddings else 0}, model={model}"
            )

            return embeddings

        try:
            return await _call_cohere_api()
        except Exception as e:
            logger.error(f"Cohere API error: {e}")
            raise Exception(f"Failed to generate embeddings via Cohere API: {e}") from e


__all__ = ["EmbeddingService"]
