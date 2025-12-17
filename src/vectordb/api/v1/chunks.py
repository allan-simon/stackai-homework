"""Chunk API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from ...domain.schemas.chunk import ChunkBatchReplace, ChunkCreate, ChunkResponse, ChunkUpdate
from ...domain.schemas.common import PaginatedResponse
from ...services.chunk_service import ChunkService
from ..dependencies import get_chunk_service

# Nested routes for creation/listing
router = APIRouter(tags=["chunks"])


@router.post(
    "/documents/{document_id}/chunks",
    response_model=ChunkResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new chunk",
    description="Create a new chunk within a document. Supports idempotency via Idempotency-Key header.",
)
async def create_chunk(
    document_id: str,
    chunk_data: ChunkCreate,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Optional idempotency key to prevent duplicate operations on retry",
        ),
    ] = None,
) -> ChunkResponse:
    return await service.create_chunk(document_id, chunk_data, idempotency_key=idempotency_key)


@router.get(
    "/documents/{document_id}/chunks",
    response_model=PaginatedResponse[ChunkResponse],
    summary="List all chunks in a document",
    description="Get a paginated list of all chunks within a specific document",
)
async def list_chunks(
    document_id: str,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
    page: Annotated[int, Query(ge=1, description="Page number (1-indexed)")] = 1,
) -> PaginatedResponse[ChunkResponse]:
    return await service.list_chunks_by_document(document_id, page=page, page_size=100)


@router.put(
    "/documents/{document_id}/chunks",
    response_model=list[ChunkResponse],
    summary="Replace all chunks in a document",
    description="""
    Replace all existing chunks in a document with a new set of chunks.

    This is an atomic operation:
    - All chunks are validated first
    - If any validation fails, no changes are made
    - All existing chunks are deleted
    - All new chunks are created
    - Vectors are updated in the index

    Passing an empty chunks array will delete all chunks from the document.

    This endpoint is idempotent by nature (PUT semantics).
    """,
)
async def replace_all_chunks(
    document_id: str,
    batch_data: ChunkBatchReplace,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
) -> list[ChunkResponse]:
    return await service.replace_all_chunks(document_id, batch_data)


@router.get(
    "/chunks/{chunk_id}",
    response_model=ChunkResponse,
    summary="Get chunk by ID",
    description="Retrieve a specific chunk by its ID",
)
async def get_chunk(
    chunk_id: str,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
) -> ChunkResponse:
    return await service.get_chunk(chunk_id)


@router.put(
    "/chunks/{chunk_id}",
    response_model=ChunkResponse,
    summary="Update chunk",
    description="Update an existing chunk (partial update supported)",
)
async def update_chunk(
    chunk_id: str,
    update_data: ChunkUpdate,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
) -> ChunkResponse:
    return await service.update_chunk(chunk_id, update_data)


@router.delete(
    "/chunks/{chunk_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete chunk",
    description="Delete a chunk",
)
async def delete_chunk(
    chunk_id: str,
    service: Annotated[ChunkService, Depends(get_chunk_service)],
) -> None:
    await service.delete_chunk(chunk_id)
