"""Dependency injection for FastAPI endpoints."""

from typing import Annotated, cast

from fastapi import Depends, Request

from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from ..repositories.library import LibraryRepository
from ..services.chunk_service import ChunkService
from ..services.document_service import DocumentService
from ..services.embedding_service import EmbeddingService
from ..services.index_manager import IndexManager
from ..services.library_service import LibraryService
from ..services.search_service import SearchService
from ..services.text_search_service import TextSearchService
from ..storage.database import Database, get_database


def get_db() -> Database:
    return get_database()


def get_library_repository(db: Annotated[Database, Depends(get_db)]) -> LibraryRepository:
    return LibraryRepository(db)


def get_document_repository(db: Annotated[Database, Depends(get_db)]) -> DocumentRepository:
    return DocumentRepository(db)


def get_chunk_repository(db: Annotated[Database, Depends(get_db)]) -> ChunkRepository:
    return ChunkRepository(db)


def get_index_manager(request: Request) -> IndexManager:
    """Get application-scoped IndexManager singleton.

    IndexManager stores vector indexes in memory, so it must be shared
    across all requests. It's created once at application startup and
    stored in app.state.

    This ensures indexes persist across all requests, fixing the bug where
    indexes would be lost if IndexManager was created per-request.
    """
    return cast(IndexManager, request.app.state.index_manager)


def get_library_service(
    repository: Annotated[LibraryRepository, Depends(get_library_repository)],
    request: Request,
) -> LibraryService:
    # Get write coordinator if Raft is enabled
    write_coordinator = getattr(request.app.state, "write_coordinator", None)
    return LibraryService(repository, write_coordinator)


def get_document_service(
    document_repo: Annotated[DocumentRepository, Depends(get_document_repository)],
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
    chunk_repo: Annotated[ChunkRepository, Depends(get_chunk_repository)],
    request: Request,
) -> DocumentService:
    # Get write coordinator if Raft is enabled
    write_coordinator = getattr(request.app.state, "write_coordinator", None)
    return DocumentService(document_repo, library_repo, chunk_repo, write_coordinator)


def get_chunk_service(
    chunk_repo: Annotated[ChunkRepository, Depends(get_chunk_repository)],
    document_repo: Annotated[DocumentRepository, Depends(get_document_repository)],
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
    index_manager: Annotated[IndexManager, Depends(get_index_manager)],
    request: Request,
) -> ChunkService:
    # Get write coordinator if Raft is enabled
    write_coordinator = getattr(request.app.state, "write_coordinator", None)
    return ChunkService(chunk_repo, document_repo, library_repo, index_manager, write_coordinator)


def get_search_service(
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
    chunk_repo: Annotated[ChunkRepository, Depends(get_chunk_repository)],
    document_repo: Annotated[DocumentRepository, Depends(get_document_repository)],
    index_manager: Annotated[IndexManager, Depends(get_index_manager)],
) -> SearchService:
    return SearchService(library_repo, chunk_repo, document_repo, index_manager)


def get_embedding_service() -> EmbeddingService:
    """Get EmbeddingService instance.

    This service is stateless and can be created per-request.
    In a future microservice architecture, this could be replaced
    with an HTTP client to a separate embedding service.
    """
    return EmbeddingService()


def get_text_search_service(
    embedding_service: Annotated[EmbeddingService, Depends(get_embedding_service)],
    search_service: Annotated[SearchService, Depends(get_search_service)],
) -> TextSearchService:
    """Get TextSearchService instance.

    This service orchestrates embedding generation and vector search.
    It demonstrates clean separation between text processing and
    vector operations, facilitating future microservice extraction.
    """
    return TextSearchService(embedding_service, search_service)
