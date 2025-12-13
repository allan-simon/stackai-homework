"""Library service for business logic operations."""

import logging

from ..domain.exceptions import (
    InvalidIndexTypeError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
)
from ..domain.models.library import Library
from ..domain.schemas.library import LibraryCreate, LibraryResponse, LibraryUpdate
from ..repositories.library import LibraryRepository

logger = logging.getLogger(__name__)


class LibraryService:
    """Service for library business logic.

    Handles validation, business rules, and orchestration of library operations.
    """

    VALID_INDEX_TYPES = ("flat", "ivf", "hnsw")

    def __init__(self, repository: LibraryRepository):
        self.repository = repository

    async def create_library(self, create_data: LibraryCreate) -> LibraryResponse:
        """Create a new library with validation."""
        # Validate index type
        if create_data.index_type not in self.VALID_INDEX_TYPES:
            raise InvalidIndexTypeError(create_data.index_type, list(self.VALID_INDEX_TYPES))

        # Validate vector dimension
        if create_data.vector_dimension <= 0:
            raise ValidationError("Vector dimension must be positive", field="vector_dimension")

        # Check for name uniqueness
        existing = await self.repository.get_by_name(create_data.name)
        if existing is not None:
            raise ResourceAlreadyExistsError("Library", create_data.name)

        # Create domain model
        library = Library.create(
            name=create_data.name,
            description=create_data.description,
            vector_dimension=create_data.vector_dimension,
            index_type=create_data.index_type,
            index_config=create_data.index_config,
            metadata=create_data.metadata,
        )

        # Persist to database
        created = await self.repository.create(library)
        logger.info(f"Created library: {created.library_id} ({created.name})")

        return self._to_response(created)

    async def get_library(self, library_id: str) -> LibraryResponse:
        """Get a library by ID."""
        library = await self.repository.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        return self._to_response(library)

    async def list_libraries(self) -> list[LibraryResponse]:
        """List all libraries."""
        libraries = await self.repository.list_all()
        return [self._to_response(lib) for lib in libraries]

    async def update_library(self, library_id: str, update_data: LibraryUpdate) -> LibraryResponse:
        """Update an existing library (partial updates supported)."""
        # Get existing library
        library = await self.repository.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Check name uniqueness if name is being updated
        if update_data.name is not None and update_data.name != library.name:
            existing = await self.repository.get_by_name(update_data.name)
            if existing is not None:
                raise ResourceAlreadyExistsError("Library", update_data.name)
            library.name = update_data.name

        # Apply updates
        if update_data.description is not None:
            library.description = update_data.description

        if update_data.metadata is not None:
            library.metadata = update_data.metadata

        # Persist changes
        updated = await self.repository.update(library)
        logger.info(f"Updated library: {updated.library_id}")

        return self._to_response(updated)

    async def delete_library(self, library_id: str) -> None:
        """Delete a library by ID."""
        deleted = await self.repository.delete(library_id)
        if not deleted:
            raise ResourceNotFoundError("Library", library_id)

        logger.info(f"Deleted library: {library_id}")

    def _to_response(self, library: Library) -> LibraryResponse:
        """Convert domain model to response schema."""
        return LibraryResponse(
            library_id=library.library_id,
            name=library.name,
            description=library.description,
            vector_dimension=library.vector_dimension,
            index_type=library.index_type,
            index_config=library.index_config,
            metadata=library.metadata,
            document_count=library.document_count,
            chunk_count=library.chunk_count,
            created_at=library.created_at,
        )
