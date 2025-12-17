"""Raft State Machine adapter for applying log entries to SQLite.

This module provides the bridge between Raft consensus and the vector database
storage layer. It deserializes Raft log entries and applies them to the appropriate
repositories (chunks, documents, libraries).
"""

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Optional, cast

import numpy as np

from vectordb.clustering.raft_state import LogEntry
from vectordb.domain.models.chunk import Chunk
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.types import ChunkId, DocumentId, LibraryId
from vectordb.indexing.ivf_index import IVFIndex
from vectordb.repositories.chunk import ChunkRepository
from vectordb.repositories.document import DocumentRepository
from vectordb.repositories.idempotency import IdempotencyRepository
from vectordb.repositories.library import LibraryRepository

if TYPE_CHECKING:
    from vectordb.services.index_manager import IndexManager

logger = logging.getLogger(__name__)


def _parse_datetime(value: Any) -> datetime:
    """Parse datetime from various formats.

    Args:
        value: Datetime as string, datetime object, or None

    Returns:
        Parsed datetime object, or current UTC time if None
    """
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        # Parse ISO format string
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return datetime.now(UTC)


class RaftStateMachine:
    """State machine that applies Raft log entries to SQLite repositories.

    This class acts as the bridge between Raft consensus and the database layer.
    When a log entry is committed by Raft, this class deserializes it and
    applies the corresponding operation to SQLite.

    The state machine is idempotent - entries can be safely applied multiple
    times (though Raft ensures they're only applied once in practice).
    """

    def __init__(
        self,
        chunk_repo: ChunkRepository,
        document_repo: DocumentRepository,
        library_repo: LibraryRepository,
        idempotency_repo: IdempotencyRepository,
        index_manager: Optional["IndexManager"] = None,
    ):
        """Initialize the state machine with repository dependencies.

        Args:
            chunk_repo: Repository for chunk operations
            document_repo: Repository for document operations
            library_repo: Repository for library operations
            idempotency_repo: Repository for idempotency key operations
            index_manager: Optional index manager for vector index operations
        """
        self.chunk_repo = chunk_repo
        self.document_repo = document_repo
        self.library_repo = library_repo
        self.idempotency_repo = idempotency_repo
        self.index_manager = index_manager

    async def _ensure_ivf_trained(self, library_id: LibraryId) -> None:
        """Ensure IVF index is trained before insert operations.

        IVF indexes require training with a batch of vectors before they can be used.
        This method checks if the index is an untrained IVF index and trains it with
        all existing vectors in the library if needed.

        Args:
            library_id: Library ID to check and train if needed

        Note:
            This is a no-op for non-IVF indexes or if index_manager is not available.
        """
        if not self.index_manager:
            return

        # Get the index
        index = await self.index_manager.get_index(library_id)

        # Access the underlying index (unwrap from LibraryIndex wrapper)
        underlying_index = index._index

        # Check if it's an IVF index that needs training
        if isinstance(underlying_index, IVFIndex) and not underlying_index.is_trained():
            logger.info(f"IVF index for library {library_id} is not trained. Auto-training now...")

            # Fetch all existing chunks for this library to use as training data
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
                logger.debug(
                    f"No existing vectors to train IVF index for library {library_id}. "
                    f"Will train with first insert."
                )

    async def apply_log_entry(self, entry: LogEntry) -> None:
        """Apply a committed log entry to the database.

        This is the main entry point called by Raft when a log entry is committed.
        The entry's command_type determines which operation to perform.

        Args:
            entry: The committed log entry to apply

        Raises:
            ValueError: If the command_type is unknown
        """
        command_type = entry.command_type
        command = entry.command

        logger.info(
            f"Applying log entry {entry.index} (term={entry.term}, " f"command_type={command_type})"
        )

        # Dispatch to appropriate handler based on command type
        match command_type:
            case "create_chunk":
                await self._apply_create_chunk(command)
            case "update_chunk":
                await self._apply_update_chunk(command)
            case "delete_chunk":
                await self._apply_delete_chunk(command)
            case "replace_all_chunks":
                await self._apply_replace_all_chunks(command)
            case "create_document":
                await self._apply_create_document(command)
            case "update_document":
                await self._apply_update_document(command)
            case "delete_document":
                await self._apply_delete_document(command)
            case "create_library":
                await self._apply_create_library(command)
            case "update_library":
                await self._apply_update_library(command)
            case "delete_library":
                await self._apply_delete_library(command)
            case _:
                raise ValueError(f"Unknown command type: {command_type}")

    # =========================================================================
    # Chunk Operations
    # =========================================================================

    async def _apply_create_chunk(self, command: dict[str, Any]) -> None:
        """Apply create_chunk operation to database and index.

        Args:
            command: Dict containing chunk data (with optional idempotency_key)
        """
        chunk_id = command["chunk_id"]
        idempotency_key = command.get("idempotency_key")

        # Check idempotency key first (if provided)
        if idempotency_key:
            existing_key = await self.idempotency_repo.get_by_id(idempotency_key)
            if existing_key is not None:
                logger.info(
                    f"Duplicate create_chunk operation detected (key={idempotency_key}). "
                    f"Returning existing resource: {existing_key.resource_id}"
                )
                return

        # Check if chunk already exists by ID (existing idempotency)
        existing_chunk = await self.chunk_repo.get_by_id(chunk_id)
        if existing_chunk is not None:
            logger.debug(f"Chunk {chunk_id} already exists, skipping create (idempotent)")
            return

        # Create chunk
        chunk = Chunk(
            chunk_id=chunk_id,
            document_id=command["document_id"],
            start_offset=command.get("start_offset", 0),
            end_offset=command.get("end_offset", 0),
            content=command["content"],
            vector=command["vector"],
            metadata=command.get("metadata", {}),
            created_at=_parse_datetime(command.get("created_at")),
        )

        # Create chunk in database
        await self.chunk_repo.create(chunk)

        # Add chunk_id to document's chunk list
        await self.document_repo.add_chunk_id(DocumentId(chunk.document_id), chunk_id)

        # Add to vector index if IndexManager is available
        if self.index_manager and "library_id" in command:
            try:
                library_id = LibraryId(command["library_id"])
                index = await self.index_manager.get_index(library_id)

                # Ensure IVF index is trained (if applicable)
                await self._ensure_ivf_trained(library_id)

                # Check if this is an untrained IVF index with no existing vectors
                # In this case, train with just this one vector
                underlying_index = index._index
                if isinstance(underlying_index, IVFIndex) and not underlying_index.is_trained():
                    logger.info(
                        f"Training IVF index with first vector (chunk {chunk_id}) "
                        f"for library {library_id}"
                    )
                    underlying_index.train(
                        cast(
                            list[tuple[ChunkId, list[float] | np.ndarray]],
                            [(chunk_id, chunk.vector)],
                        )
                    )
                    # Training already inserts the vector, so we're done
                elif (
                    isinstance(underlying_index, IVFIndex)
                    and chunk_id in underlying_index._chunk_to_cluster
                ):
                    # Already inserted during training, skip
                    pass
                else:
                    # For non-IVF indexes or IVF that needs manual insert
                    await index.insert(chunk_id, chunk.vector)

                logger.info(f"Created chunk {chunk_id} and added to index for library {library_id}")
            except Exception as e:
                logger.error(f"Failed to add chunk {chunk_id} to index: {e}")
                # Don't fail the entire operation if index update fails
        else:
            logger.info(f"Created chunk {chunk_id} (no index update)")

        # Store idempotency key (if provided)
        if idempotency_key:
            try:
                await self.idempotency_repo.store(
                    key=idempotency_key,
                    operation="create_chunk",
                    resource_id=chunk_id,
                    ttl_hours=24,
                )
                logger.debug(f"Stored idempotency key: {idempotency_key}")
            except Exception as e:
                logger.warning(f"Failed to store idempotency key {idempotency_key}: {e}")

    async def _apply_update_chunk(self, command: dict[str, Any]) -> None:
        """Apply update_chunk operation to database.

        Args:
            command: Dict containing chunk_id and fields to update
        """
        chunk_id = command["chunk_id"]

        # Get existing chunk
        chunk = await self.chunk_repo.get_by_id(chunk_id)
        if chunk is None:
            logger.warning(f"Cannot update chunk {chunk_id}: not found")
            return

        # Update fields
        if "content" in command:
            chunk.content = command["content"]
        if "vector" in command:
            chunk.vector = command["vector"]
        if "metadata" in command:
            chunk.metadata = command["metadata"]

        await self.chunk_repo.update(chunk)
        logger.info(f"Updated chunk {chunk_id}")

    async def _apply_delete_chunk(self, command: dict[str, Any]) -> None:
        """Apply delete_chunk operation to database.

        Args:
            command: Dict containing chunk_id to delete
        """
        chunk_id = command["chunk_id"]

        # Check if chunk exists (idempotency)
        existing = await self.chunk_repo.get_by_id(chunk_id)
        if existing is None:
            logger.debug(f"Chunk {chunk_id} already deleted, skipping (idempotent)")
            return

        await self.chunk_repo.delete(chunk_id)
        logger.info(f"Deleted chunk {chunk_id}")

    async def _apply_replace_all_chunks(self, command: dict[str, Any]) -> None:
        """Apply replace_all_chunks operation to database and index.

        This operation atomically replaces all chunks in a document with a new set.
        It's idempotent - if the exact same chunks already exist, it's a no-op.

        Args:
            command: Dict containing document_id, chunks list, and library_id
        """
        document_id = command["document_id"]
        chunks_data = command.get("chunks", [])
        library_id = command.get("library_id")

        logger.info(
            f"Applying replace_all_chunks for document {document_id}: "
            f"{len(chunks_data)} chunks, library {library_id}"
        )

        # Get existing chunks for the document
        existing_chunks = await self.chunk_repo.list_by_document(DocumentId(document_id))
        existing_chunk_ids = [chunk.chunk_id for chunk in existing_chunks]

        # Delete all existing chunks from database
        if existing_chunk_ids:
            deleted_count = await self.chunk_repo.delete_by_document(DocumentId(document_id))
            logger.info(f"Deleted {deleted_count} existing chunks for document {document_id}")

            # Remove all old vectors from index
            if self.index_manager and library_id:
                try:
                    index = await self.index_manager.get_index(library_id)
                    for chunk_id in existing_chunk_ids:
                        await index.delete(chunk_id)
                    logger.info(f"Removed {len(existing_chunk_ids)} vectors from index")
                except Exception as e:
                    logger.error(f"Failed to remove vectors from index: {e}")
                    # Don't fail the entire operation if index update fails

        # Clear document's chunk_ids list
        await self.document_repo.clear_chunk_ids(DocumentId(document_id))

        # If no new chunks, we're done (delete all case)
        if not chunks_data:
            logger.info(f"Replaced all chunks with empty list for document {document_id}")
            return

        # Create new chunks
        new_chunks = []
        for chunk_data in chunks_data:
            chunk = Chunk(
                chunk_id=chunk_data["chunk_id"],
                document_id=chunk_data["document_id"],
                start_offset=chunk_data.get("start_offset", 0),
                end_offset=chunk_data.get("end_offset", 0),
                content=chunk_data.get("content", ""),
                vector=chunk_data["vector"],
                metadata=chunk_data.get("metadata", {}),
                created_at=_parse_datetime(chunk_data.get("created_at")),
            )
            new_chunks.append(chunk)

        # Batch insert all new chunks
        await self.chunk_repo.create_many(new_chunks)

        # Update document's chunk_ids list
        new_chunk_ids = [chunk.chunk_id for chunk in new_chunks]
        for chunk_id in new_chunk_ids:
            await self.document_repo.add_chunk_id(DocumentId(document_id), chunk_id)

        # Add all new vectors to index
        if self.index_manager and library_id:
            try:
                lib_id = LibraryId(library_id)
                index = await self.index_manager.get_index(lib_id)

                # Ensure IVF index is trained (if applicable)
                # Note: After deleting all old chunks, _ensure_ivf_trained won't find any existing vectors
                # So we need to train with the new chunks if IVF is not trained
                underlying_index = index._index
                if (
                    isinstance(underlying_index, IVFIndex)
                    and not underlying_index.is_trained()
                    and new_chunks
                ):
                    logger.info(
                        f"Training IVF index with {len(new_chunks)} new vectors "
                        f"for library {lib_id}"
                    )
                    training_vectors = cast(
                        list[tuple[ChunkId, list[float] | np.ndarray]],
                        [(chunk.chunk_id, chunk.vector) for chunk in new_chunks],
                    )
                    underlying_index.train(training_vectors)
                    # Note: train() already inserts the vectors into the index, so we don't need to insert them again
                else:
                    # For non-IVF indexes or already-trained IVF, insert normally
                    for chunk in new_chunks:
                        await index.insert(chunk.chunk_id, chunk.vector)

                logger.info(
                    f"Created {len(new_chunks)} chunks and added to index for library {lib_id}"
                )
            except Exception as e:
                logger.error(f"Failed to add vectors to index: {e}")
                # Don't fail the entire operation if index update fails
        else:
            logger.info(f"Created {len(new_chunks)} chunks (no index update)")

        logger.info(
            f"Replaced all chunks for document {document_id}: "
            f"deleted {len(existing_chunk_ids)}, created {len(new_chunks)}"
        )

    # =========================================================================
    # Document Operations
    # =========================================================================

    async def _apply_create_document(self, command: dict[str, Any]) -> None:
        """Apply create_document operation to database.

        Args:
            command: Dict containing document data (with optional idempotency_key)
        """
        document_id = command["document_id"]
        idempotency_key = command.get("idempotency_key")

        # Check idempotency key first (if provided)
        if idempotency_key:
            existing_key = await self.idempotency_repo.get_by_id(idempotency_key)
            if existing_key is not None:
                logger.info(
                    f"Duplicate create_document operation detected (key={idempotency_key}). "
                    f"Returning existing resource: {existing_key.resource_id}"
                )
                return

        # Check if document already exists by ID (existing idempotency)
        existing_doc = await self.document_repo.get_by_id(document_id)
        if existing_doc is not None:
            logger.debug(f"Document {document_id} already exists, skipping create (idempotent)")
            return

        # Create document
        document = Document(
            document_id=document_id,
            library_id=command["library_id"],
            title=command.get("title", ""),
            content=command.get("content", ""),
            metadata=command.get("metadata", {}),
            chunk_ids=command.get("chunk_ids", []),
            created_at=_parse_datetime(command.get("created_at")),
        )

        await self.document_repo.create(document)
        logger.info(f"Created document {document_id}")

        # Store idempotency key (if provided)
        if idempotency_key:
            try:
                await self.idempotency_repo.store(
                    key=idempotency_key,
                    operation="create_document",
                    resource_id=document_id,
                    ttl_hours=24,
                )
                logger.debug(f"Stored idempotency key: {idempotency_key}")
            except Exception as e:
                # Don't fail the operation if idempotency key storage fails
                # (the document is already created, which is what matters)
                logger.warning(f"Failed to store idempotency key {idempotency_key}: {e}")

    async def _apply_update_document(self, command: dict[str, Any]) -> None:
        """Apply update_document operation to database.

        Args:
            command: Dict containing document_id and fields to update
        """
        document_id = command["document_id"]

        # Get existing document
        document = await self.document_repo.get_by_id(document_id)
        if document is None:
            logger.warning(f"Cannot update document {document_id}: not found")
            return

        # Update fields
        if "title" in command:
            document.title = command["title"]
        if "metadata" in command:
            document.metadata = command["metadata"]

        await self.document_repo.update(document)
        logger.info(f"Updated document {document_id}")

    async def _apply_delete_document(self, command: dict[str, Any]) -> None:
        """Apply delete_document operation to database.

        Args:
            command: Dict containing document_id to delete
        """
        document_id = command["document_id"]

        # Check if document exists (idempotency)
        existing = await self.document_repo.get_by_id(document_id)
        if existing is None:
            logger.debug(f"Document {document_id} already deleted, skipping (idempotent)")
            return

        await self.document_repo.delete(document_id)
        logger.info(f"Deleted document {document_id}")

    # =========================================================================
    # Library Operations
    # =========================================================================

    async def _apply_create_library(self, command: dict[str, Any]) -> None:
        """Apply create_library operation to database.

        Args:
            command: Dict containing library data (with optional idempotency_key)
        """
        library_id = command["library_id"]
        idempotency_key = command.get("idempotency_key")

        # Check idempotency key first (if provided)
        if idempotency_key:
            existing_key = await self.idempotency_repo.get_by_id(idempotency_key)
            if existing_key is not None:
                logger.info(
                    f"Duplicate create_library operation detected (key={idempotency_key}). "
                    f"Returning existing resource: {existing_key.resource_id}"
                )
                return

        # Check if library already exists by ID (existing idempotency)
        existing_lib = await self.library_repo.get_by_id(library_id)
        if existing_lib is not None:
            logger.debug(f"Library {library_id} already exists, skipping create (idempotent)")
            return

        # Create library
        library = Library(
            library_id=library_id,
            name=command["name"],
            description=command.get("description", ""),
            vector_dimension=command.get("vector_dimension", 384),
            index_type=command.get("index_type", "flat"),
            index_config=command.get("index_config", {}),
            metadata=command.get("metadata", {}),
            created_at=_parse_datetime(command.get("created_at")),
        )

        await self.library_repo.create(library)
        logger.info(f"Created library {library_id}")

        # Store idempotency key (if provided)
        if idempotency_key:
            try:
                await self.idempotency_repo.store(
                    key=idempotency_key,
                    operation="create_library",
                    resource_id=library_id,
                    ttl_hours=24,
                )
                logger.debug(f"Stored idempotency key: {idempotency_key}")
            except Exception as e:
                logger.warning(f"Failed to store idempotency key {idempotency_key}: {e}")

    async def _apply_update_library(self, command: dict[str, Any]) -> None:
        """Apply update_library operation to database.

        Args:
            command: Dict containing library_id and fields to update
        """
        library_id = command["library_id"]

        # Get existing library
        library = await self.library_repo.get_by_id(library_id)
        if library is None:
            logger.warning(f"Cannot update library {library_id}: not found")
            return

        # Update fields
        if "name" in command:
            library.name = command["name"]
        if "description" in command:
            library.description = command["description"]
        if "metadata" in command:
            library.metadata = command["metadata"]

        await self.library_repo.update(library)
        logger.info(f"Updated library {library_id}")

    async def _apply_delete_library(self, command: dict[str, Any]) -> None:
        """Apply delete_library operation to database.

        Args:
            command: Dict containing library_id to delete
        """
        library_id = command["library_id"]

        # Check if library exists (idempotency)
        existing = await self.library_repo.get_by_id(library_id)
        if existing is None:
            logger.debug(f"Library {library_id} already deleted, skipping (idempotent)")
            return

        await self.library_repo.delete(library_id)
        logger.info(f"Deleted library {library_id}")
