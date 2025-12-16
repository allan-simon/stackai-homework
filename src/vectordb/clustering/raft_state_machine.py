"""Raft State Machine adapter for applying log entries to SQLite.

This module provides the bridge between Raft consensus and the vector database
storage layer. It deserializes Raft log entries and applies them to the appropriate
repositories (chunks, documents, libraries).
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Optional

from vectordb.clustering.raft_state import LogEntry
from vectordb.domain.models.chunk import Chunk
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.types import DocumentId
from vectordb.repositories.chunk import ChunkRepository
from vectordb.repositories.document import DocumentRepository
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

    # Index operation retry configuration
    INDEX_RETRY_ATTEMPTS = 3
    INDEX_RETRY_DELAY_BASE = 0.1  # 100ms base delay
    INDEX_RETRY_MAX_DELAY = 2.0  # 2s max delay

    def __init__(
        self,
        chunk_repo: ChunkRepository,
        document_repo: DocumentRepository,
        library_repo: LibraryRepository,
        index_manager: Optional["IndexManager"] = None,
    ):
        """Initialize the state machine with repository dependencies.

        Args:
            chunk_repo: Repository for chunk operations
            document_repo: Repository for document operations
            library_repo: Repository for library operations
            index_manager: Optional index manager for vector index operations
        """
        self.chunk_repo = chunk_repo
        self.document_repo = document_repo
        self.library_repo = library_repo
        self.index_manager = index_manager

    async def _retry_index_operation(
        self,
        operation_name: str,
        operation_fn: Any,
    ) -> bool:
        """Retry an index operation with exponential backoff.

        Args:
            operation_name: Name of the operation for logging
            operation_fn: Callable (sync or async) that performs the index operation

        Returns:
            True if operation succeeded, False if all retries failed
        """
        last_error = None

        for attempt in range(1, self.INDEX_RETRY_ATTEMPTS + 1):
            try:
                # Call the operation (handle both sync and async)
                result = operation_fn()
                if asyncio.iscoroutine(result):
                    await result

                if attempt == 1:
                    logger.info(f"{operation_name} succeeded")
                else:
                    logger.info(
                        f"{operation_name} succeeded on attempt {attempt}/{self.INDEX_RETRY_ATTEMPTS}"
                    )
                return True

            except Exception as e:
                last_error = e
                if attempt < self.INDEX_RETRY_ATTEMPTS:
                    # Calculate exponential backoff delay
                    delay = min(
                        self.INDEX_RETRY_DELAY_BASE * (2 ** (attempt - 1)),
                        self.INDEX_RETRY_MAX_DELAY,
                    )
                    logger.warning(
                        f"{operation_name} failed (attempt {attempt}/{self.INDEX_RETRY_ATTEMPTS}): {e}. "
                        f"Retrying in {delay:.2f}s..."
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.critical(
                        f"{operation_name} failed after {self.INDEX_RETRY_ATTEMPTS} attempts: {last_error}. "
                        "DATA INCONSISTENCY: Chunk exists in database but NOT in index!"
                    )

        return False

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
            command: Dict containing chunk data (chunk_id, document_id, content, vector, library_id, etc.)
        """
        chunk = Chunk(
            chunk_id=command["chunk_id"],
            document_id=command["document_id"],
            start_offset=command.get("start_offset", 0),
            end_offset=command.get("end_offset", 0),
            content=command["content"],
            vector=command["vector"],
            metadata=command.get("metadata", {}),
            created_at=_parse_datetime(command.get("created_at")),
        )

        # Check if chunk already exists (idempotency)
        existing = await self.chunk_repo.get_by_id(chunk.chunk_id)
        if existing is not None:
            logger.debug(f"Chunk {chunk.chunk_id} already exists, skipping create (idempotent)")
            return

        # Create chunk in database
        await self.chunk_repo.create(chunk)

        # Add chunk_id to document's chunk list
        await self.document_repo.add_chunk_id(DocumentId(chunk.document_id), chunk.chunk_id)

        # Add to vector index if IndexManager is available
        if self.index_manager and "library_id" in command:
            index = await self.index_manager.get_index(command["library_id"])

            # Retry index insert with exponential backoff
            success = await self._retry_index_operation(
                operation_name=f"Index insert for chunk {chunk.chunk_id}",
                operation_fn=lambda: index.insert(chunk.chunk_id, chunk.vector),
            )

            if success:
                logger.info(
                    f"Created chunk {chunk.chunk_id} and added to index for library {command['library_id']}"
                )
            else:
                # Log critical error - this is a data consistency issue
                # Chunk exists in DB but NOT in index (search won't find it)
                logger.critical(
                    f"CRITICAL: Chunk {chunk.chunk_id} created in database but FAILED to add to index "
                    f"after {self.INDEX_RETRY_ATTEMPTS} retries. DATA INCONSISTENCY DETECTED!"
                )
        else:
            logger.info(f"Created chunk {chunk.chunk_id} (no index update)")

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

    # =========================================================================
    # Document Operations
    # =========================================================================

    async def _apply_create_document(self, command: dict[str, Any]) -> None:
        """Apply create_document operation to database.

        Args:
            command: Dict containing document data
        """
        document = Document(
            document_id=command["document_id"],
            library_id=command["library_id"],
            title=command.get("title", ""),
            content=command.get("content", ""),
            metadata=command.get("metadata", {}),
            chunk_ids=command.get("chunk_ids", []),
            created_at=_parse_datetime(command.get("created_at")),
        )

        # Check if document already exists (idempotency)
        existing = await self.document_repo.get_by_id(document.document_id)
        if existing is not None:
            logger.debug(
                f"Document {document.document_id} already exists, " f"skipping create (idempotent)"
            )
            return

        await self.document_repo.create(document)
        logger.info(f"Created document {document.document_id}")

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
            command: Dict containing library data
        """
        library = Library(
            library_id=command["library_id"],
            name=command["name"],
            description=command.get("description", ""),
            vector_dimension=command.get("vector_dimension", 384),
            index_type=command.get("index_type", "flat"),
            index_config=command.get("index_config", {}),
            metadata=command.get("metadata", {}),
            created_at=_parse_datetime(command.get("created_at")),
        )

        # Check if library already exists (idempotency)
        existing = await self.library_repo.get_by_id(library.library_id)
        if existing is not None:
            logger.debug(
                f"Library {library.library_id} already exists, " f"skipping create (idempotent)"
            )
            return

        await self.library_repo.create(library)
        logger.info(f"Created library {library.library_id}")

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
