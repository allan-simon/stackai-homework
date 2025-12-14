"""Text search service that orchestrates embedding generation + vector search.

This service bridges natural language queries with vector search by:
1. Converting text queries to embeddings (via EmbeddingService)
2. Performing vector search (via SearchService)

Design for future extraction:
- Clean separation between embedding and search
- EmbeddingService can be replaced with HTTP calls to separate service
- Minimal coupling to facilitate microservice architecture
"""

import logging
from typing import Any

from ..domain.exceptions import ValidationError
from ..domain.schemas.search import SearchRequest, SearchResponse
from ..domain.types import LibraryId
from .embedding_service import EmbeddingService
from .search_service import SearchService

logger = logging.getLogger(__name__)


class TextSearchService:
    """Service for performing semantic search with natural language queries.

    This service orchestrates the text-to-embedding-to-search pipeline,
    providing a simple interface for users who want to search using
    natural language instead of pre-computed vectors.

    Architecture note:
    This service demonstrates composition of two independent services:
    - EmbeddingService: Can be extracted to separate microservice
    - SearchService: Core vector database functionality

    Future microservice architecture:
    1. Deploy EmbeddingService as separate service
    2. Update this service to call embedding service via HTTP
    3. Deploy as API gateway or keep in vectordb service
    """

    def __init__(
        self,
        embedding_service: EmbeddingService,
        search_service: SearchService,
    ):
        """Initialize the text search service.

        Args:
            embedding_service: Service for generating embeddings from text
            search_service: Service for performing vector searches
        """
        self.embedding_service = embedding_service
        self.search_service = search_service

    async def search_text(
        self,
        library_id: LibraryId,
        query_text: str,
        k: int = 10,
        filters: dict[str, Any] | None = None,
        include_vectors: bool = False,
    ) -> SearchResponse:
        """Perform semantic search using natural language query.

        This method:
        1. Validates input
        2. Generates embedding from query text
        3. Performs vector search
        4. Returns results

        Args:
            library_id: Library to search in
            query_text: Natural language query text (e.g., "quantum mechanics principles")
            k: Number of results to return (default: 10, max: 1000)
            filters: Optional metadata filters to apply
            include_vectors: Whether to include vectors in response

        Returns:
            SearchResponse with results sorted by similarity

        Raises:
            ValidationError: If query_text is empty or k is invalid
            ResourceNotFoundError: If library does not exist
            Exception: If embedding generation or search fails

        Example:
            >>> response = await service.search_text(
            ...     library_id="lib-123",
            ...     query_text="machine learning algorithms",
            ...     k=5
            ... )
            >>> for result in response.results:
            ...     print(f"{result.content}: {result.score}")
        """
        # Validate input
        if not query_text or not query_text.strip():
            raise ValidationError("Query text cannot be empty", field="query_text")

        if k <= 0 or k > 1000:
            raise ValidationError("k must be between 1 and 1000", field="k")

        logger.info(
            f"Text search request: library={library_id}, query_length={len(query_text)}, k={k}"
        )

        try:
            # Step 1: Generate embedding from query text
            logger.debug("Generating embedding for query text")
            query_vector = await self.embedding_service.generate_embedding(
                text=query_text, input_type="search_query"
            )

            logger.info(f"Generated query embedding: dimension={len(query_vector)}")

            # Step 2: Perform vector search
            search_request = SearchRequest(
                query_vector=query_vector,
                k=k,
                filters=filters or {},
                include_vectors=include_vectors,
            )

            results = await self.search_service.search(library_id, search_request)

            logger.info(
                f"Text search completed: found {results.total} results for query '{query_text[:50]}...'"
            )

            return results

        except ValidationError:
            # Re-raise validation errors as-is
            raise
        except Exception as e:
            logger.error(f"Text search failed: {e}", exc_info=True)
            raise Exception(f"Text search failed: {e}") from e


__all__ = ["TextSearchService"]
