"""Dependency injection for FastAPI endpoints."""

from typing import Annotated

from fastapi import Depends

from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from ..repositories.library import LibraryRepository
from ..services.chunk_service import ChunkService
from ..services.document_service import DocumentService
from ..services.index_manager import IndexManager
from ..services.library_service import LibraryService
from ..storage.database import Database, get_database


def get_db() -> Database:
    return get_database()


def get_library_repository(db: Annotated[Database, Depends(get_db)]) -> LibraryRepository:
    return LibraryRepository(db)


def get_document_repository(db: Annotated[Database, Depends(get_db)]) -> DocumentRepository:
    return DocumentRepository(db)


def get_chunk_repository(db: Annotated[Database, Depends(get_db)]) -> ChunkRepository:
    return ChunkRepository(db)


def get_index_manager(
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
) -> IndexManager:
    return IndexManager(library_repo)


def get_library_service(
    repository: Annotated[LibraryRepository, Depends(get_library_repository)],
) -> LibraryService:
    return LibraryService(repository)


def get_document_service(
    document_repo: Annotated[DocumentRepository, Depends(get_document_repository)],
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
    chunk_repo: Annotated[ChunkRepository, Depends(get_chunk_repository)],
) -> DocumentService:
    return DocumentService(document_repo, library_repo, chunk_repo)


def get_chunk_service(
    chunk_repo: Annotated[ChunkRepository, Depends(get_chunk_repository)],
    document_repo: Annotated[DocumentRepository, Depends(get_document_repository)],
    library_repo: Annotated[LibraryRepository, Depends(get_library_repository)],
    index_manager: Annotated[IndexManager, Depends(get_index_manager)],
) -> ChunkService:
    return ChunkService(chunk_repo, document_repo, library_repo, index_manager)
