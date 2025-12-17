"""Library service for business logic operations."""

import logging
from typing import Optional

from ..clustering.raft_write_coordinator import RaftWriteCoordinator
from ..domain.exceptions import (
    InvalidIndexTypeError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
)
from ..domain.models.library import Library
from ..domain.schemas.common import PaginatedResponse, PaginationMetadata
from ..domain.schemas.library import LibraryCreate, LibraryResponse, LibraryUpdate
from ..repositories.library import LibraryRepository

logger = logging.getLogger(__name__)


class LibraryService:
    """Service for library business logic.

    Handles validation, business rules, and orchestration of library operations.
    """

    VALID_INDEX_TYPES = ("flat", "ivf", "hnsw")

    def __init__(
        self,
        repository: LibraryRepository,
        write_coordinator: Optional[RaftWriteCoordinator] = None,
    ):
        """Initialize the library service.

        Args:
            repository: Library repository for data access
            write_coordinator: Optional Raft write coordinator for distributed writes
        """
        self.repository = repository
        self.write_coordinator = write_coordinator

    async def create_library(
        self, create_data: LibraryCreate, idempotency_key: str | None = None
    ) -> LibraryResponse:
        """Create a new library with validation.

        Args:
            create_data: Library creation data
            idempotency_key: Optional idempotency key to prevent duplicate operations on retry

        Raises:
            InvalidIndexTypeError: If index type is not valid
            ValidationError: If validation fails
            ResourceAlreadyExistsError: If library name already exists
            NotLeaderError: If Raft is enabled and this node is not the leader
        """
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

        # Route through Raft if coordinator is available
        if self.write_coordinator:
            logger.info(f"Routing library creation through Raft: {library.library_id}")

            # Prepare command for Raft log entry
            command = {
                "library_id": library.library_id,
                "name": library.name,
                "description": library.description,
                "vector_dimension": library.vector_dimension,
                "index_type": library.index_type,
                "index_config": library.index_config,
                "metadata": library.metadata,
                "created_at": library.created_at.isoformat(),
                "idempotency_key": idempotency_key,
            }

            # Replicate through Raft consensus
            await self.write_coordinator.write(
                command_type="create_library",
                command=command,
            )

            # After commit, the state machine will have applied it
            # Fetch the created library from repository
            created = await self.repository.get_by_id(library.library_id)
            if created is None:
                # This shouldn't happen, but handle gracefully
                raise RuntimeError(
                    f"Library {library.library_id} was committed but not found in repository"
                )

            logger.info(f"Library {created.library_id} replicated via Raft")
        else:
            # Direct write (single-node mode)
            created = await self.repository.create(library)
            logger.info(f"Created library: {created.library_id} ({created.name})")

        return self._to_response(created)

    async def get_library(self, library_id: str) -> LibraryResponse:
        library = await self.repository.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        return self._to_response(library)

    async def list_libraries(
        self, page: int = 1, page_size: int = 100
    ) -> PaginatedResponse[LibraryResponse]:
        """List libraries with pagination.

        Args:
            page: Page number (1-indexed)
            page_size: Number of items per page

        Returns:
            Paginated response with libraries and metadata
        """
        # Calculate offset
        offset = (page - 1) * page_size

        # Get total count and paginated data
        total_items = await self.repository.count_all()
        libraries = await self.repository.list_all(limit=page_size, offset=offset)

        # Calculate pagination metadata
        total_pages = (total_items + page_size - 1) // page_size  # Ceiling division
        has_next = page < total_pages
        has_previous = page > 1

        pagination = PaginationMetadata(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
            has_next=has_next,
            has_previous=has_previous,
        )

        return PaginatedResponse(
            data=[self._to_response(lib) for lib in libraries],
            pagination=pagination,
        )

    async def update_library(self, library_id: str, update_data: LibraryUpdate) -> LibraryResponse:
        """Update an existing library.

        Raises:
            ResourceNotFoundError: If library does not exist
            ResourceAlreadyExistsError: If new name already exists
            NotLeaderError: If Raft is enabled and this node is not the leader
        """
        library = await self.repository.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Check name uniqueness if name is being updated
        if update_data.name is not None and update_data.name != library.name:
            existing = await self.repository.get_by_name(update_data.name)
            if existing is not None:
                raise ResourceAlreadyExistsError("Library", update_data.name)

        # Route through Raft if coordinator is available
        if self.write_coordinator:
            logger.info(f"Routing library update through Raft: {library_id}")

            # Prepare command for Raft log entry
            command = {
                "library_id": library_id,
                "name": update_data.name,
                "description": update_data.description,
                "metadata": update_data.metadata,
            }

            # Replicate through Raft consensus
            await self.write_coordinator.write(
                command_type="update_library",
                command=command,
            )

            # After commit, fetch the updated library
            updated = await self.repository.get_by_id(library_id)
            if updated is None:
                raise RuntimeError(
                    f"Library {library_id} was committed but not found in repository"
                )

            logger.info(f"Library {updated.library_id} update replicated via Raft")
        else:
            # Direct write (single-node mode)
            # Apply updates
            if update_data.name is not None:
                library.name = update_data.name

            if update_data.description is not None:
                library.description = update_data.description

            if update_data.metadata is not None:
                library.metadata = update_data.metadata

            # Persist changes
            updated = await self.repository.update(library)
            logger.info(f"Updated library: {updated.library_id}")

        return self._to_response(updated)

    async def delete_library(self, library_id: str) -> None:
        """Delete a library.

        Raises:
            ResourceNotFoundError: If library does not exist
            NotLeaderError: If Raft is enabled and this node is not the leader
        """
        # Check library exists
        library = await self.repository.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Route through Raft if coordinator is available
        if self.write_coordinator:
            logger.info(f"Routing library deletion through Raft: {library_id}")

            # Prepare command for Raft log entry
            command = {
                "library_id": library_id,
            }

            # Replicate through Raft consensus
            await self.write_coordinator.write(
                command_type="delete_library",
                command=command,
            )

            logger.info(f"Library {library_id} deletion replicated via Raft")
        else:
            # Direct write (single-node mode)
            deleted = await self.repository.delete(library_id)
            if not deleted:
                raise ResourceNotFoundError("Library", library_id)

            logger.info(f"Deleted library: {library_id}")

    def _to_response(self, library: Library) -> LibraryResponse:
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
