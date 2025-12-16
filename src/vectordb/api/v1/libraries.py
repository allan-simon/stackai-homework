"""Library API endpoints.

All error handling is done via global exception handlers registered in main.py.
This keeps the endpoints clean and focuses on the happy path.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from ...domain.schemas.common import PaginatedResponse
from ...domain.schemas.library import LibraryCreate, LibraryResponse, LibraryUpdate
from ...domain.schemas.search import SearchRequest, SearchResponse, TextSearchRequest
from ...domain.types import LibraryId
from ...services.library_service import LibraryService
from ...services.search_service import SearchService
from ...services.text_search_service import TextSearchService
from ..dependencies import get_library_service, get_search_service, get_text_search_service

router = APIRouter(prefix="/libraries", tags=["libraries"])


@router.post(
    "",
    response_model=LibraryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new library",
    description="Create a new vector library with specified configuration. Supports idempotency via Idempotency-Key header.",
)
async def create_library(
    library_data: LibraryCreate,
    service: Annotated[LibraryService, Depends(get_library_service)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Optional idempotency key to prevent duplicate operations on retry",
        ),
    ] = None,
) -> LibraryResponse:
    return await service.create_library(library_data, idempotency_key=idempotency_key)


@router.get(
    "",
    response_model=PaginatedResponse[LibraryResponse],
    summary="List all libraries",
    description="Get a paginated list of all vector libraries",
)
async def list_libraries(
    service: Annotated[LibraryService, Depends(get_library_service)],
    page: Annotated[int, Query(ge=1, description="Page number (1-indexed)")] = 1,
) -> PaginatedResponse[LibraryResponse]:
    return await service.list_libraries(page=page, page_size=100)


@router.get(
    "/{library_id}",
    response_model=LibraryResponse,
    summary="Get library by ID",
    description="Retrieve a specific library by its ID",
)
async def get_library(
    library_id: str,
    service: Annotated[LibraryService, Depends(get_library_service)],
) -> LibraryResponse:
    return await service.get_library(library_id)


@router.put(
    "/{library_id}",
    response_model=LibraryResponse,
    summary="Update library",
    description="Update an existing library (partial update supported)",
)
async def update_library(
    library_id: str,
    update_data: LibraryUpdate,
    service: Annotated[LibraryService, Depends(get_library_service)],
) -> LibraryResponse:
    return await service.update_library(library_id, update_data)


@router.delete(
    "/{library_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete library",
    description="Delete a library and all its associated documents and chunks",
)
async def delete_library(
    library_id: str,
    service: Annotated[LibraryService, Depends(get_library_service)],
) -> None:
    await service.delete_library(library_id)


@router.post(
    "/{library_id}/search",
    response_model=SearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Search library with vector",
    description="Perform k-NN similarity search in a library using a pre-computed query vector",
)
async def search_library(
    library_id: str,
    search_request: SearchRequest,
    service: Annotated[SearchService, Depends(get_search_service)],
) -> SearchResponse:
    return await service.search(LibraryId(library_id), search_request)


@router.post(
    "/{library_id}/search/text",
    response_model=SearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Search library with natural language",
    description=(
        "Perform semantic search using natural language query. "
        "The text is converted to an embedding via Cohere API, then vector search is performed. "
        "This endpoint is designed to be easily extractable to a separate microservice."
    ),
)
async def search_library_text(
    library_id: str,
    search_request: TextSearchRequest,
    service: Annotated[TextSearchService, Depends(get_text_search_service)],
) -> SearchResponse:
    """Search library using natural language query.

    This endpoint demonstrates clean architecture with separable concerns:
    - EmbeddingService: Can be extracted to separate service for independent scaling
    - TextSearchService: Orchestrates embedding + search, minimal coupling
    - SearchService: Core vector database operations

    Future microservice path:
    1. Deploy EmbeddingService as HTTP service
    2. Update TextSearchService to call embedding service via HTTP
    3. Deploy as API gateway or keep in vectordb
    """
    return await service.search_text(
        library_id=LibraryId(library_id),
        query_text=search_request.query_text,
        k=search_request.k,
        filters=search_request.filters,
        include_vectors=search_request.include_vectors,
    )
