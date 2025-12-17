"""Search service for k-NN vector search operations.

This module provides the business logic for performing similarity searches
across vector indexes. It handles search execution, result fetching, and
optional metadata filtering.
"""

import logging

from ..domain.exceptions import ResourceNotFoundError, ValidationError
from ..domain.schemas.chunk import ChunkWithScore
from ..domain.schemas.search import SearchRequest, SearchResponse
from ..domain.types import LibraryId
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from ..repositories.library import LibraryRepository
from .filter_service import FilterService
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
        document_repository: DocumentRepository,
        index_manager: IndexManager,
        filter_service: FilterService | None = None,
    ):
        """Initialize the search service.

        Args:
            library_repository: Repository for library metadata access
            chunk_repository: Repository for chunk data retrieval
            document_repository: Repository for document metadata access
            index_manager: Manager for vector index access
            filter_service: Service for metadata filtering (optional, creates default if None)
        """
        self.library_repo = library_repository
        self.chunk_repo = chunk_repository
        self.document_repo = document_repository
        self.index_manager = index_manager
        self.filter_service = filter_service or FilterService()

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
        search_results = await index.search(search_request.query_vector, k=search_request.k)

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

        # Fetch full chunk details from database with content extracted via SQL
        chunk_ids = [chunk_id for chunk_id, _ in search_results]
        chunk_ids_str = [str(cid) for cid in chunk_ids]
        chunks = await self.chunk_repo.get_by_ids_with_content(chunk_ids_str)

        # Create a mapping of chunk_id -> (chunk, score) for easy lookup
        chunk_map = {chunk.chunk_id: chunk for chunk in chunks}
        score_map = {chunk_id: score for chunk_id, score in search_results}

        # If filters are provided, fetch documents to filter by document metadata
        document_map = {}
        if search_request.filters:
            # Get unique document IDs from chunks
            unique_doc_ids = list(set(chunk.document_id for chunk in chunks))
            # Fetch all documents
            for doc_id in unique_doc_ids:
                document = await self.document_repo.get_by_id(doc_id)
                if document:
                    document_map[doc_id] = document

        # Build results with scores, maintaining search order
        results = []
        for chunk_id in chunk_ids:
            if chunk_id not in chunk_map:
                logger.warning(f"Chunk {chunk_id} found in index but not in database")
                continue

            chunk = chunk_map[chunk_id]
            score = score_map[chunk_id]

            # Apply metadata filters if provided (check both chunk and document metadata)
            if search_request.filters:
                # Combine chunk metadata with document metadata
                # Chunk metadata takes precedence over document metadata
                filter_metadata = {}

                # First, add document metadata (if document exists)
                document = document_map.get(chunk.document_id)
                if document:
                    filter_metadata.update(document.metadata)
                    filter_metadata["created_at"] = document.created_at.isoformat()

                # Then, add chunk metadata (overrides document metadata)
                filter_metadata.update(chunk.metadata)

                if not self.filter_service.matches_filters(filter_metadata, search_request.filters):
                    continue

            # Create ChunkWithScore with conditional vector inclusion
            result = ChunkWithScore(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                start_offset=chunk.start_offset,
                end_offset=chunk.end_offset,
                content=chunk.content,
                vector=chunk.vector if search_request.include_vectors else [],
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


__all__ = ["SearchService"]
