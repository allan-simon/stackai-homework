"""Document API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from ...domain.schemas.common import PaginatedResponse
from ...domain.schemas.document import DocumentCreate, DocumentResponse, DocumentUpdate
from ...services.document_service import DocumentService
from ..dependencies import get_document_service

router = APIRouter(tags=["documents"])


@router.post(
    "/libraries/{library_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new document",
    description="Create a new document within a library. Supports idempotency via Idempotency-Key header.",
)
async def create_document(
    library_id: str,
    document_data: DocumentCreate,
    service: Annotated[DocumentService, Depends(get_document_service)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Optional idempotency key to prevent duplicate operations on retry",
        ),
    ] = None,
) -> DocumentResponse:
    return await service.create_document(library_id, document_data, idempotency_key=idempotency_key)


@router.get(
    "/libraries/{library_id}/documents",
    response_model=PaginatedResponse[DocumentResponse],
    summary="List all documents in a library",
    description="Get a paginated list of all documents within a specific library",
)
async def list_documents(
    library_id: str,
    service: Annotated[DocumentService, Depends(get_document_service)],
    page: Annotated[int, Query(ge=1, description="Page number (1-indexed)")] = 1,
) -> PaginatedResponse[DocumentResponse]:
    return await service.list_documents_by_library(library_id, page=page, page_size=100)


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    summary="Get document by ID",
    description="Retrieve a specific document by its ID",
)
async def get_document(
    document_id: str,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentResponse:
    return await service.get_document(document_id)


@router.put(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    summary="Update document",
    description="Update an existing document (partial update supported)",
)
async def update_document(
    document_id: str,
    update_data: DocumentUpdate,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentResponse:
    return await service.update_document(document_id, update_data)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete document",
    description="Delete a document and all its associated chunks",
)
async def delete_document(
    document_id: str,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> None:
    await service.delete_document(document_id)
