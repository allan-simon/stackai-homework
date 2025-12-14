"""Search service for k-NN vector search operations.

This module provides the business logic for performing similarity searches
across vector indexes. It handles search execution, result fetching, and
optional metadata filtering.
"""

import logging
from typing import Any

from ..domain.exceptions import ResourceNotFoundError, ValidationError
from ..domain.schemas.chunk import ChunkWithScore
from ..domain.schemas.search import SearchRequest, SearchResponse
from ..domain.types import LibraryId
from ..repositories.chunk import ChunkRepository
from ..repositories.library import LibraryRepository
from .index_manager import IndexManager

logger = logging.getLogger(__name__)


class SearchService:
    """Service for vector similarity search operations.

    This service orchestrates k-NN searches by:
    1. Validating the library and query vector
    2. Performing similarity search using the vector index
    3. Fetching full chunk details from the database
    4. Applying optional metadata filters
    5. Formatting results as ChunkWithScore objects

    The service integrates with IndexManager for index access and ChunkRepository
    for chunk data retrieval.
    """

    def __init__(
        self,
        library_repository: LibraryRepository,
        chunk_repository: ChunkRepository,
        index_manager: IndexManager,
    ):
        """Initialize the search service.

        Args:
            library_repository: Repository for library metadata access
            chunk_repository: Repository for chunk data retrieval
            index_manager: Manager for vector index access
        """
        self.library_repo = library_repository
        self.chunk_repo = chunk_repository
        self.index_manager = index_manager

    async def search(self, library_id: LibraryId, search_request: SearchRequest) -> SearchResponse:
        """Perform k-NN similarity search in a library.

        This method:
        1. Validates that the library exists
        2. Validates query vector dimension matches library dimension
        3. Performs k-NN search using the vector index
        4. Fetches full chunk details from database
        5. Applies optional metadata filters
        6. Returns results sorted by similarity score

        Args:
            library_id: Library to search in
            search_request: Search parameters (query_vector, k, filters, include_vectors)

        Returns:
            SearchResponse with results sorted by similarity (highest first)

        Raises:
            ResourceNotFoundError: If library does not exist
            ValidationError: If query vector dimension doesn't match library dimension

        Example:
            >>> request = SearchRequest(
            ...     query_vector=[0.1, 0.2, 0.3],
            ...     k=10,
            ...     filters={"author": "John Doe"}
            ... )
            >>> response = await search_service.search(library_id, request)
            >>> for result in response.results:
            ...     print(f"{result.chunk_id}: {result.score}")
        """
        # Validate library exists
        library = await self.library_repo.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Validate query vector dimension
        if len(search_request.query_vector) != library.vector_dimension:
            raise ValidationError(
                f"Query vector dimension {len(search_request.query_vector)} does not match "
                f"library dimension {library.vector_dimension}",
                field="query_vector",
            )

        # Get the index and perform search
        index = await self.index_manager.get_index(library_id)
        search_results = index.search(search_request.query_vector, k=search_request.k)

        logger.info(
            f"Performed search in library {library_id}: "
            f"found {len(search_results)} results for k={search_request.k}"
        )

        # If no results, return empty response
        if not search_results:
            return SearchResponse(
                results=[],
                total=0,
                query_dimension=len(search_request.query_vector),
            )

        # Fetch full chunk details from database
        chunk_ids = [chunk_id for chunk_id, _ in search_results]
        chunks = await self.chunk_repo.get_by_ids(chunk_ids)

        # Create a mapping of chunk_id -> (chunk, score) for easy lookup
        chunk_map = {chunk.chunk_id: chunk for chunk in chunks}
        score_map = {chunk_id: score for chunk_id, score in search_results}

        # Build results with scores, maintaining search order
        results = []
        for chunk_id in chunk_ids:
            if chunk_id not in chunk_map:
                logger.warning(f"Chunk {chunk_id} found in index but not in database")
                continue

            chunk = chunk_map[chunk_id]
            score = score_map[chunk_id]

            # Apply metadata filters if provided
            if search_request.filters:
                if not self._matches_filters(chunk.metadata, search_request.filters):
                    continue

            # Create ChunkWithScore
            # Note: Currently always includes vector due to schema validation.
            # TODO: Add support for excluding vectors to save bandwidth
            result = ChunkWithScore(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                content=chunk.content,
                vector=chunk.vector,
                metadata=chunk.metadata,
                created_at=chunk.created_at,
                score=score,
            )
            results.append(result)

        logger.info(
            f"Returning {len(results)} results after filtering (original: {len(search_results)})"
        )

        return SearchResponse(
            results=results,
            total=len(results),
            query_dimension=len(search_request.query_vector),
        )

    def _matches_filters(self, metadata: dict[str, Any], filters: dict[str, Any]) -> bool:
        """Check if metadata matches the provided filters.

        This implements simple equality-based filtering. Each filter key-value
        pair must match the corresponding metadata value.

        Supports nested keys using dot notation (e.g., "author.name").

        Args:
            metadata: Chunk metadata to check
            filters: Filter key-value pairs to match

        Returns:
            True if all filters match, False otherwise

        Example:
            >>> metadata = {"author": "John", "year": 2024, "tags": ["python"]}
            >>> filters = {"author": "John", "year": 2024}
            >>> _matches_filters(metadata, filters)
            True
        """
        for key, expected_value in filters.items():
            # Support nested keys with dot notation (e.g., "author.name")
            actual_value = self._get_nested_value(metadata, key)

            # If key doesn't exist, filter doesn't match
            if actual_value is None and key not in metadata:
                return False

            # Simple equality check
            if actual_value != expected_value:
                return False

        return True

    def _get_nested_value(self, data: dict[str, Any], key: str) -> Any:
        """Get a nested value from a dictionary using dot notation.

        Args:
            data: Dictionary to search in
            key: Key path (e.g., "author.name" or "tags")

        Returns:
            Value at the key path, or None if not found

        Example:
            >>> data = {"author": {"name": "John", "age": 30}}
            >>> _get_nested_value(data, "author.name")
            'John'
        """
        keys = key.split(".")
        value = data

        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return None

        return value


__all__ = ["SearchService"]
