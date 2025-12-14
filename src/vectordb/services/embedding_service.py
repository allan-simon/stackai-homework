"""Embedding generation service using Cohere API.

This service is designed to be isolated and extractable to a separate microservice.
It encapsulates all embedding generation logic and can be easily replaced with
different providers or deployed independently.

Design considerations for future extraction:
- No dependencies on other vectordb services (only config)
- Async interface for scalability
- Clear error handling and retry logic
- Can be deployed as a separate service with minimal changes
"""

import logging
from typing import List

import cohere
from cohere import AsyncClient

from ..config import settings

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

        logger.info("EmbeddingService initialized with Cohere API")

    async def generate_embedding(
        self, text: str, model: str = "embed-english-v3.0", input_type: str = "search_query"
    ) -> List[float]:
        """Generate embedding for a single text query.

        This method calls the Cohere API to convert text into a dense vector
        representation suitable for semantic search.

        Args:
            text: Text to generate embedding for
            model: Cohere embedding model to use (default: embed-english-v3.0)
            input_type: Type of input text (search_query, search_document, classification, clustering)

        Returns:
            List of floats representing the embedding vector

        Raises:
            ValueError: If text is empty or API key is invalid
            Exception: If Cohere API call fails

        Example:
            >>> service = EmbeddingService()
            >>> embedding = await service.generate_embedding("quantum mechanics")
            >>> len(embedding)
            1024  # embed-english-v3.0 dimension
        """
        if not text or not text.strip():
            raise ValueError("Text cannot be empty")

        try:
            logger.debug(f"Generating embedding for text (length: {len(text)} chars)")

            response = await self._client.embed(texts=[text], model=model, input_type=input_type)

            # Extract the first (and only) embedding
            embedding = response.embeddings[0]

            logger.info(
                f"Generated embedding successfully: dimension={len(embedding)}, model={model}"
            )

            return embedding

        except cohere.errors.CohereAPIError as e:
            logger.error(f"Cohere API error: {e}")
            raise Exception(f"Failed to generate embedding via Cohere API: {e}") from e
        except Exception as e:
            logger.error(f"Unexpected error generating embedding: {e}")
            raise

    async def generate_embeddings_batch(
        self,
        texts: List[str],
        model: str = "embed-english-v3.0",
        input_type: str = "search_document",
    ) -> List[List[float]]:
        """Generate embeddings for multiple texts in a batch.

        More efficient than calling generate_embedding() multiple times.
        Useful for indexing documents.

        Args:
            texts: List of texts to generate embeddings for
            model: Cohere embedding model to use
            input_type: Type of input text

        Returns:
            List of embedding vectors, one per input text

        Raises:
            ValueError: If texts list is empty
            Exception: If Cohere API call fails

        Example:
            >>> service = EmbeddingService()
            >>> texts = ["quantum mechanics", "machine learning", "python programming"]
            >>> embeddings = await service.generate_embeddings_batch(texts)
            >>> len(embeddings)
            3
        """
        if not texts:
            raise ValueError("Texts list cannot be empty")

        try:
            logger.debug(f"Generating embeddings for {len(texts)} texts in batch")

            response = await self._client.embed(texts=texts, model=model, input_type=input_type)

            embeddings = response.embeddings

            logger.info(
                f"Generated {len(embeddings)} embeddings successfully: "
                f"dimension={len(embeddings[0]) if embeddings else 0}, model={model}"
            )

            return embeddings

        except cohere.errors.CohereAPIError as e:
            logger.error(f"Cohere API error: {e}")
            raise Exception(f"Failed to generate embeddings via Cohere API: {e}") from e
        except Exception as e:
            logger.error(f"Unexpected error generating embeddings: {e}")
            raise

    async def close(self) -> None:
        """Close the Cohere client connection.

        Call this during application shutdown to clean up resources.
        """
        await self._client.close()
        logger.info("EmbeddingService client closed")


__all__ = ["EmbeddingService"]
