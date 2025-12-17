"""Chunk service for business logic operations."""

import logging
from typing import Any, Optional, cast

import numpy as np

from ..clustering.raft_write_coordinator import RaftWriteCoordinator
from ..domain.exceptions import ResourceNotFoundError, ValidationError
from ..domain.models.chunk import Chunk
from ..domain.schemas.chunk import ChunkBatchReplace, ChunkCreate, ChunkResponse, ChunkUpdate
from ..domain.schemas.common import PaginatedResponse, PaginationMetadata
from ..domain.types import ChunkId, DocumentId, LibraryId
from ..indexing.ivf_index import IVFIndex
from ..repositories.chunk import ChunkRepository
from ..repositories.document import DocumentRepository
from ..repositories.library import LibraryRepository
from .index_manager import IndexManager

logger = logging.getLogger(__name__)


class ChunkService:
    """Service for chunk business logic.

    Handles validation, business rules, and orchestration of chunk operations.
    Integrates with IndexManager to keep vector indexes in sync with CRUD operations.
    """

    def __init__(
        self,
        chunk_repository: ChunkRepository,
        document_repository: DocumentRepository,
        library_repository: LibraryRepository,
        index_manager: IndexManager,
        write_coordinator: Optional[RaftWriteCoordinator] = None,
    ):
        """Initialize the chunk service.

        Args:
            chunk_repository: Chunk repository for data access
            document_repository: Document repository for validation and updates
            library_repository: Library repository for validation
            index_manager: Index manager for vector index operations
            write_coordinator: Optional Raft write coordinator for distributed writes
        """
        self.chunk_repo = chunk_repository
        self.document_repo = document_repository
        self.library_repo = library_repository
        self.index_manager = index_manager
        self.write_coordinator = write_coordinator

    async def _ensure_ivf_trained(self, library_id: LibraryId) -> None:
        """Ensure IVF index is trained before insert operations.

        IVF indexes require training with a batch of vectors before they can be used.
        This method checks if the index is an untrained IVF index and trains it with
        all existing vectors in the library if needed.

        The IVF index can adapt to any number of training vectors (even 1), so this
        method works regardless of how many vectors are already in the library.

        Args:
            library_id: Library ID to check and train if needed

        Note:
            This is a no-op for non-IVF indexes (flat, hnsw) which don't require training.
        """
        # Get the index
        index = await self.index_manager.get_index(library_id)

        # Access the underlying index (unwrap from LibraryIndex wrapper)
        underlying_index = index._index

        # Check if it's an IVF index that needs training
        if isinstance(underlying_index, IVFIndex) and not underlying_index.is_trained():
            logger.info(f"IVF index for library {library_id} is not trained. Auto-training now...")

            # Fetch all existing chunks for this library to use as training data
            # We need to get all documents first, then all chunks
            documents = await self.document_repo.list_by_library(library_id)
            all_chunks = []
            for doc in documents:
                chunks = await self.chunk_repo.list_by_document(DocumentId(doc.document_id))
                all_chunks.extend(chunks)

            if all_chunks:
                # Prepare training vectors: list of (chunk_id, vector) tuples
                training_vectors = cast(
                    list[tuple[ChunkId, list[float] | np.ndarray]],
                    [(chunk.chunk_id, chunk.vector) for chunk in all_chunks],
                )

                # Train the index with existing vectors
                underlying_index.train(training_vectors)
                logger.info(
                    f"IVF index trained with {len(training_vectors)} existing vectors "
                    f"for library {library_id}"
                )
            else:
                # No existing vectors - we'll train with the first vector when it's inserted
                logger.debug(
                    f"No existing vectors to train IVF index for library {library_id}. "
                    f"Will train with first insert."
                )
                # Note: We don't train here because we need at least 1 vector to train
                # The insert logic will handle training with the first vector

    async def create_chunk(
        self, document_id: str, create_data: ChunkCreate, idempotency_key: str | None = None
    ) -> ChunkResponse:
        """Create a new chunk with validation.

        Args:
            document_id: Document ID from URL path
            create_data: Chunk creation data
            idempotency_key: Optional idempotency key to prevent duplicate operations on retry

        Returns:
            Created chunk response

        Raises:
            ResourceNotFoundError: If document does not exist
            ValidationError: If validation fails
            NotLeaderError: If Raft is enabled and this node is not the leader
        """
        # Validate document exists
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        # Get library to validate vector dimension
        library = await self.library_repo.get_by_id(document.library_id)
        if library is None:
            raise ResourceNotFoundError("Library", document.library_id)

        # Validate vector dimension matches library configuration
        if len(create_data.vector) != library.vector_dimension:
            raise ValidationError(
                f"Vector dimension {len(create_data.vector)} does not match library dimension {library.vector_dimension}",
                field="vector",
            )

        # Validate offsets
        if create_data.start_offset < 0 or create_data.end_offset <= create_data.start_offset:
            raise ValidationError(
                "Invalid offsets: end_offset must be greater than start_offset", field="offsets"
            )

        # Create domain model (content never stored, always extracted on-demand)
        chunk = Chunk.create(
            document_id=DocumentId(document_id),
            start_offset=create_data.start_offset,
            end_offset=create_data.end_offset,
            vector=create_data.vector,
            metadata=create_data.metadata,
        )

        # Route through Raft if coordinator is available
        if self.write_coordinator:
            logger.info(f"Routing chunk creation through Raft: {chunk.chunk_id}")

            # Prepare command for Raft log entry
            command = {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "start_offset": chunk.start_offset,
                "end_offset": chunk.end_offset,
                "content": chunk.content,
                "vector": chunk.vector,
                "metadata": chunk.metadata,
                "created_at": chunk.created_at.isoformat(),
                "library_id": document.library_id,  # For index updates
                "idempotency_key": idempotency_key,
            }

            # Replicate through Raft consensus
            await self.write_coordinator.write(
                command_type="create_chunk",
                command=command,
            )

            # After commit, the state machine will have applied it
            # Fetch the created chunk from repository
            created = await self.chunk_repo.get_by_id(chunk.chunk_id)
            if created is None:
                # This shouldn't happen, but handle gracefully
                raise Exception(f"Chunk {chunk.chunk_id} not found after Raft commit")

            logger.info(f"Chunk {created.chunk_id} created via Raft and replicated to cluster")
        else:
            # Single-node mode: Direct database write
            logger.debug(f"Creating chunk directly (no Raft): {chunk.chunk_id}")
            created = await self.chunk_repo.create(chunk)

            # Add chunk_id to document's chunk list
            await self.document_repo.add_chunk_id(DocumentId(document_id), created.chunk_id)

            # Add vector to index
            index = await self.index_manager.get_index(document.library_id)

            # Ensure IVF index is trained (if applicable)
            await self._ensure_ivf_trained(document.library_id)

            # Check if this is an untrained IVF index with no existing vectors
            # In this case, train with just this one vector
            underlying_index = index._index
            if isinstance(underlying_index, IVFIndex) and not underlying_index.is_trained():
                logger.info(
                    f"Training IVF index with first vector (chunk {created.chunk_id}) "
                    f"for library {document.library_id}"
                )
                underlying_index.train(
                    cast(
                        list[tuple[ChunkId, list[float] | np.ndarray]],
                        [(created.chunk_id, created.vector)],
                    )
                )
                # Training already inserts the vector, so we're done
            elif (
                isinstance(underlying_index, IVFIndex)
                and created.chunk_id in underlying_index._chunk_to_cluster
            ):
                # Already inserted during training, skip
                pass
            else:
                # For non-IVF indexes or IVF that needs manual insert
                await index.insert(created.chunk_id, created.vector)

            logger.info(
                f"Created chunk: {created.chunk_id} for document {created.document_id} "
                f"and added to index for library {document.library_id}"
            )

        return await self._to_response(created)

    async def replace_all_chunks(
        self, document_id: str, batch_data: ChunkBatchReplace
    ) -> list[ChunkResponse]:
        """Replace all chunks in a document with new chunks.

        This is an atomic operation: all chunks are validated first, then
        all old chunks are deleted, then all new chunks are created.
        If any validation fails, no changes are made.

        Args:
            document_id: Document ID from URL path
            batch_data: Batch of chunks to replace existing chunks with

        Returns:
            List of created chunk responses (empty if batch_data.chunks is empty)

        Raises:
            ResourceNotFoundError: If document does not exist
            ValidationError: If any chunk validation fails
            NotLeaderError: If Raft is enabled and this node is not the leader
        """
        # Validate document exists
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        # Get library to validate vector dimension
        library = await self.library_repo.get_by_id(document.library_id)
        if library is None:
            raise ResourceNotFoundError("Library", document.library_id)

        # Validate ALL chunks first (fail fast before any writes)
        for i, chunk_data in enumerate(batch_data.chunks):
            # Validate vector dimension
            if len(chunk_data.vector) != library.vector_dimension:
                raise ValidationError(
                    f"Chunk {i}: Vector dimension {len(chunk_data.vector)} does not match library dimension {library.vector_dimension}",
                    field=f"chunks[{i}].vector",
                )

            # Validate offsets
            if chunk_data.start_offset < 0 or chunk_data.end_offset <= chunk_data.start_offset:
                raise ValidationError(
                    f"Chunk {i}: Invalid offsets, end_offset must be greater than start_offset",
                    field=f"chunks[{i}].offsets",
                )

        # Create new chunk domain models for Raft or direct creation
        new_chunks = []
        for chunk_data in batch_data.chunks:
            chunk = Chunk.create(
                document_id=DocumentId(document_id),
                start_offset=chunk_data.start_offset,
                end_offset=chunk_data.end_offset,
                vector=chunk_data.vector,
                metadata=chunk_data.metadata,
            )
            new_chunks.append(chunk)

        # Route through Raft if coordinator is available
        if self.write_coordinator:
            logger.info(
                f"Routing replace_all_chunks through Raft: {document_id}, {len(new_chunks)} chunks"
            )

            # Prepare command for Raft log entry
            chunks_data = []
            for chunk in new_chunks:
                chunks_data.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "document_id": chunk.document_id,
                        "start_offset": chunk.start_offset,
                        "end_offset": chunk.end_offset,
                        "content": chunk.content,
                        "vector": chunk.vector,
                        "metadata": chunk.metadata,
                        "created_at": chunk.created_at.isoformat(),
                    }
                )

            command = {
                "document_id": document_id,
                "chunks": chunks_data,
                "library_id": document.library_id,
            }

            # Replicate through Raft consensus
            await self.write_coordinator.write(
                command_type="replace_all_chunks",
                command=command,
            )

            # After commit, fetch created chunks from repository
            created_chunks = await self.chunk_repo.list_by_document(DocumentId(document_id))

            logger.info(
                f"Replaced all chunks for document {document_id} via Raft: "
                f"created {len(created_chunks)} chunks"
            )
        else:
            # Single-node mode: Direct database write
            logger.debug(
                f"Replacing all chunks directly (no Raft): {document_id}, {len(new_chunks)} chunks"
            )

            # Get existing chunks for index removal
            existing_chunks = await self.chunk_repo.list_by_document(DocumentId(document_id))
            existing_chunk_ids = [chunk.chunk_id for chunk in existing_chunks]

            # Delete all existing chunks from database
            deleted_count = await self.chunk_repo.delete_by_document(DocumentId(document_id))
            logger.info(f"Deleted {deleted_count} existing chunks for document {document_id}")

            # Remove all old vectors from index
            if existing_chunk_ids:
                index = await self.index_manager.get_index(document.library_id)
                for chunk_id in existing_chunk_ids:
                    await index.delete(chunk_id)
                logger.info(f"Removed {len(existing_chunk_ids)} vectors from index")

            # Clear document's chunk_ids list
            await self.document_repo.clear_chunk_ids(DocumentId(document_id))

            # If empty list, we're done (delete all chunks case)
            if not new_chunks:
                logger.info(f"Replaced all chunks with empty list for document {document_id}")
                return []

            # Batch insert all new chunks
            created_chunks = await self.chunk_repo.create_many(new_chunks)

            # Update document's chunk_ids list
            new_chunk_ids = [chunk.chunk_id for chunk in created_chunks]
            for chunk_id in new_chunk_ids:
                await self.document_repo.add_chunk_id(DocumentId(document_id), chunk_id)

            # Add all new vectors to index
            index = await self.index_manager.get_index(document.library_id)

            # Ensure IVF index is trained (if applicable)
            # Note: After deleting all old chunks, _ensure_ivf_trained won't find any existing vectors
            # So we need to train with the new chunks if IVF is not trained
            underlying_index = index._index
            if (
                isinstance(underlying_index, IVFIndex)
                and not underlying_index.is_trained()
                and created_chunks
            ):
                logger.info(
                    f"Training IVF index with {len(created_chunks)} new vectors "
                    f"for library {document.library_id}"
                )
                training_vectors = cast(
                    list[tuple[ChunkId, list[float] | np.ndarray]],
                    [(chunk.chunk_id, chunk.vector) for chunk in created_chunks],
                )
                underlying_index.train(training_vectors)
                # Note: train() already inserts the vectors into the index, so we don't need to insert them again
            else:
                # For non-IVF indexes or already-trained IVF, insert normally
                for chunk in created_chunks:
                    await index.insert(chunk.chunk_id, chunk.vector)

            logger.info(
                f"Replaced all chunks for document {document_id}: "
                f"deleted {deleted_count}, created {len(created_chunks)}"
            )

        # Convert to responses
        responses = []
        for chunk in created_chunks:
            responses.append(await self._to_response(chunk))

        return responses

    async def get_chunk(self, chunk_id: str) -> ChunkResponse:
        # Use optimized query that extracts content via SQL JOIN + SUBSTR
        chunk = await self.chunk_repo.get_by_id_with_content(chunk_id)
        if chunk is None:
            raise ResourceNotFoundError("Chunk", chunk_id)

        # Content already extracted by SQL query, no need for _to_response
        return ChunkResponse(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            content=chunk.content,  # Extracted by SQL SUBSTR
            vector=chunk.vector,
            metadata=chunk.metadata,
            created_at=chunk.created_at,
        )

    async def list_chunks_by_document(
        self, document_id: str, page: int = 1, page_size: int = 100
    ) -> PaginatedResponse[ChunkResponse]:
        """List chunks in a document with pagination.

        Args:
            document_id: Document ID
            page: Page number (1-indexed)
            page_size: Number of items per page

        Returns:
            Paginated response with chunks and metadata

        Raises:
            ResourceNotFoundError: If document does not exist
        """
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            raise ResourceNotFoundError("Document", document_id)

        # Calculate offset
        offset = (page - 1) * page_size

        # Get total count and paginated data
        total_items = await self.chunk_repo.count_by_document(DocumentId(document_id))
        chunks = await self.chunk_repo.list_by_document(
            DocumentId(document_id), limit=page_size, offset=offset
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

        # Extract content from documents for all chunks
        chunk_responses = []
        for chunk in chunks:
            chunk_responses.append(await self._to_response(chunk))

        return PaginatedResponse(
            data=chunk_responses,
            pagination=pagination,
        )

    async def update_chunk(self, chunk_id: str, update_data: ChunkUpdate) -> ChunkResponse:
        chunk = await self.chunk_repo.get_by_id(chunk_id)
        if chunk is None:
            raise ResourceNotFoundError("Chunk", chunk_id)

        # Track if vector changed for index update
        vector_changed = False
        library_id = None

        # Apply updates with validation
        if update_data.content is not None:
            if not update_data.content.strip():
                raise ValidationError("Chunk content cannot be empty", field="content")
            chunk.content = update_data.content

        if update_data.vector is not None:
            # Validate vector dimension matches library configuration
            # Fetch library through document (chunks don't have direct library_id)
            document = await self.document_repo.get_by_id(chunk.document_id)
            if document is None:
                raise ResourceNotFoundError("Document", chunk.document_id)

            library = await self.library_repo.get_by_id(document.library_id)
            if library is None:
                raise ResourceNotFoundError("Library", document.library_id)

            if len(update_data.vector) != library.vector_dimension:
                raise ValidationError(
                    f"Vector dimension {len(update_data.vector)} does not match library dimension {library.vector_dimension}",
                    field="vector",
                )

            # Mark vector as changed for index update
            vector_changed = True
            library_id = document.library_id
            chunk.vector = update_data.vector

        if update_data.metadata is not None:
            chunk.metadata = update_data.metadata

        # Persist changes
        updated = await self.chunk_repo.update(chunk)

        # Update index if vector changed
        if vector_changed and library_id:
            index = await self.index_manager.get_index(library_id)
            # Delete old vector and insert new one
            await index.delete(updated.chunk_id)
            await index.insert(updated.chunk_id, updated.vector)
            logger.info(f"Updated chunk: {updated.chunk_id} and refreshed in index")
        else:
            logger.info(f"Updated chunk: {updated.chunk_id}")

        return await self._to_response(updated)

    async def delete_chunk(self, chunk_id: str) -> None:
        chunk = await self.chunk_repo.get_by_id(chunk_id)
        if chunk is None:
            raise ResourceNotFoundError("Chunk", chunk_id)

        # Get library_id through document for index removal
        document = await self.document_repo.get_by_id(chunk.document_id)
        if document is None:
            raise ResourceNotFoundError("Document", chunk.document_id)

        # Remove chunk_id from document's chunk list
        await self.document_repo.remove_chunk_id(chunk.document_id, chunk.chunk_id)

        # Delete the chunk from database
        deleted = await self.chunk_repo.delete(chunk_id)
        if not deleted:
            raise ResourceNotFoundError("Chunk", chunk_id)

        # Remove from index
        index = await self.index_manager.get_index(document.library_id)
        await index.delete(chunk.chunk_id)

        logger.info(f"Deleted chunk: {chunk_id} from database and index")

    async def _to_response(self, chunk: Chunk) -> ChunkResponse:
        """Convert chunk domain model to response schema.

        If chunk doesn't have content stored, extracts it from the document
        using offsets. This is the core of the offset-based design: content
        is computed on-demand from the source document.
        """
        # If chunk already has content, use it (backward compatibility)
        if chunk.content:
            content = chunk.content
        else:
            # Extract content from document using offsets
            document = await self.document_repo.get_by_id(str(chunk.document_id))
            if document:
                content = document.content[chunk.start_offset : chunk.end_offset]
            else:
                # Fallback if document not found
                content = ""

        return ChunkResponse(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            content=content,
            vector=chunk.vector,
            metadata=chunk.metadata,
            created_at=chunk.created_at,
        )
