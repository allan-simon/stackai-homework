"""Dependency injection for FastAPI endpoints."""

from typing import Annotated

from fastapi import Depends

from ..repositories.library import LibraryRepository
from ..services.library_service import LibraryService
from ..storage.database import Database, get_database


def get_db() -> Database:
    return get_database()


def get_library_repository(db: Annotated[Database, Depends(get_db)]) -> LibraryRepository:
    return LibraryRepository(db)


def get_library_service(
    repository: Annotated[LibraryRepository, Depends(get_library_repository)],
) -> LibraryService:
    return LibraryService(repository)
