"""Document service for business logic operations."""

import logging

from ..domain.exceptions import ResourceAlreadyExistsError, ResourceNotFoundError, ValidationError
from ..domain.models.document import Document
from ..domain.schemas.common import PaginatedResponse, PaginationMetadata
from ..domain.schemas.document import DocumentCreate, DocumentResponse, DocumentUpdate
from ..domain.types import LibraryId
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from ..repositories.library import LibraryRepository

logger = logging.getLogger(__name__)


class DocumentService:
    """Service for document business logic.

    Handles validation, business rules, and orchestration of document operations.
    """

    def __init__(
        self,
        document_repository: DocumentRepository,
        library_repository: LibraryRepository,
        chunk_repository: ChunkRepository,
    ):
        """Initialize the document service.

        Args:
            document_repository: Document repository for data access
            library_repository: Library repository for validation
            chunk_repository: Chunk repository for cascade operations
        """
        self.document_repo = document_repository
        self.library_repo = library_repository
        self.chunk_repo = chunk_repository

    async def create_document(
        self, library_id: str, create_data: DocumentCreate
    ) -> DocumentResponse:
        """Create a new document with validation.

        Args:
            library_id: Library ID from URL path
            create_data: Document creation data

        Returns:
            Created document response

        Raises:
            ResourceNotFoundError: If library does not exist
            ResourceAlreadyExistsError: If a document with same title exists in library
            ValidationError: If validation fails
        """
        # Validate library exists
        library = await self.library_repo.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Check for title uniqueness within library
        existing = await self.document_repo.get_by_title(LibraryId(library_id), create_data.title)
        if existing is not None:
            raise ResourceAlreadyExistsError(
                "Document",
                f"title='{create_data.title}' in library {library_id}",
            )

        # Validate content
        if not create_data.content.strip():
            raise ValidationError("Document content cannot be empty", field="content")

        # Create domain model
        document = Document.create(
            library_id=LibraryId(library_id),
            title=create_data.title,
            content=create_data.content,
            metadata=create_data.metadata,
        )

        # Persist to database
        created = await self.document_repo.create(document)
        logger.info(
            f"Created document: {created.document_id} ({created.title}) in library {created.library_id}"
        )

        # Increment library's document count
        library.increment_document_count()
        await self.library_repo.update(library)
        logger.debug(f"Incremented document count for library {library_id}")

        return self._to_response(created)

    async def get_document(self, document_id: str) -> DocumentResponse:
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        return self._to_response(document)

    async def list_documents_by_library(
        self, library_id: str, page: int = 1, page_size: int = 100
    ) -> PaginatedResponse[DocumentResponse]:
        """List documents in a library with pagination.

        Args:
            library_id: Library ID
            page: Page number (1-indexed)
            page_size: Number of items per page

        Returns:
            Paginated response with documents and metadata

        Raises:
            ResourceNotFoundError: If library does not exist
        """
        library = await self.library_repo.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        # Calculate offset
        offset = (page - 1) * page_size

        # Get total count and paginated data
        total_items = await self.document_repo.count_by_library(LibraryId(library_id))
        documents = await self.document_repo.list_by_library(
            LibraryId(library_id), limit=page_size, offset=offset
        )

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
            data=[self._to_response(doc) for doc in documents],
            pagination=pagination,
        )

    async def update_document(
        self, document_id: str, update_data: DocumentUpdate
    ) -> DocumentResponse:
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        # Check title uniqueness if title is being updated
        if update_data.title is not None and update_data.title != document.title:
            existing = await self.document_repo.get_by_title(document.library_id, update_data.title)
            if existing is not None:
                raise ResourceAlreadyExistsError(
                    "Document",
                    f"title='{update_data.title}' in library {document.library_id}",
                )
            document.title = update_data.title

        # Apply updates
        if update_data.content is not None:
            if not update_data.content.strip():
                raise ValidationError("Document content cannot be empty", field="content")
            document.content = update_data.content

        if update_data.metadata is not None:
            document.metadata = update_data.metadata

        # Persist changes
        updated = await self.document_repo.update(document)
        logger.info(f"Updated document: {updated.document_id}")

        return self._to_response(updated)

    async def delete_document(self, document_id: str) -> None:
        """Delete a document by ID.

        Cascade deletion of chunks is handled by database foreign key constraints.

        Args:
            document_id: Document identifier

        Raises:
            ResourceNotFoundError: If document not found
        """
        # Check document exists
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        # Get library to decrement count
        library = await self.library_repo.get_by_id(document.library_id)
        if library is None:
            logger.warning(
                f"Library {document.library_id} not found when deleting document {document_id}"
            )

        # Delete the document (chunks cascade via DB FK constraint)
        deleted = await self.document_repo.delete(document_id)
        if not deleted:
            raise ResourceNotFoundError("Document", document_id)

        # Decrement library's document count
        if library:
            library.decrement_document_count()
            await self.library_repo.update(library)
            logger.debug(f"Decremented document count for library {document.library_id}")

        logger.info(f"Deleted document: {document_id}")

    def _to_response(self, document: Document) -> DocumentResponse:
        return DocumentResponse(
            document_id=document.document_id,
            library_id=document.library_id,
            title=document.title,
            content=document.content,
            metadata=document.metadata,
            chunk_ids=[str(cid) for cid in document.chunk_ids],
            created_at=document.created_at,
        )
