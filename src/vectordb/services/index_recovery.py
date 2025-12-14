"""Index recovery service for rebuilding indexes on startup.

This module provides functionality to rebuild in-memory vector indexes from
persisted data in SQLite. This enables the vector database to resume operations
after a restart without losing indexed data.
"""

import logging
from typing import Any

from ..domain.types import LibraryId
from ..repositories.chunk import ChunkRepository
from ..repositories.library import LibraryRepository
from .index_manager import IndexManager

logger = logging.getLogger(__name__)


class IndexRecoveryService:
    """Service for recovering vector indexes from SQLite on startup.

    This service rebuilds in-memory vector indexes by:
    1. Iterating through all libraries
    2. For each library, fetching all chunks with vectors
    3. Reconstructing the vector index by inserting each vector
    4. Tracking progress for observability

    This implements the "rebuild from source" persistence strategy,
    where vectors are read from SQLite and indexes are reconstructed
    on application startup.

    Attributes:
        library_repo: Repository for library metadata
        chunk_repo: Repository for chunk and vector data
        index_manager: Manager for vector index instances
        _recovery_progress: Dict tracking recovery status per library
    """

    def __init__(
        self,
        library_repository: LibraryRepository,
        chunk_repository: ChunkRepository,
        index_manager: IndexManager,
    ):
        """Initialize the index recovery service.

        Args:
            library_repository: Repository for library metadata
            chunk_repository: Repository for chunk data
            index_manager: Manager for vector index instances
        """
        self.library_repo = library_repository
        self.chunk_repo = chunk_repository
        self.index_manager = index_manager
        self._recovery_progress: dict[LibraryId, dict[str, Any]] = {}
        self._is_recovering = False
        self._recovery_complete = False

    async def recover_all_indexes(self) -> dict[str, Any]:
        """Recover all vector indexes from SQLite.

        This method:
        1. Lists all libraries in the database
        2. For each library, fetches all chunks with vectors
        3. Reconstructs the vector index by inserting vectors
        4. Tracks progress and statistics

        Returns:
            Dictionary with recovery statistics:
            - total_libraries: Number of libraries processed
            - total_vectors: Total number of vectors recovered
            - libraries: List of recovery details per library
            - duration_seconds: Time taken for recovery

        Example:
            >>> recovery_service = IndexRecoveryService(...)
            >>> stats = await recovery_service.recover_all_indexes()
            >>> print(f"Recovered {stats['total_vectors']} vectors")
        """
        import time

        self._is_recovering = True
        start_time = time.time()

        logger.info("Starting index recovery from SQLite")

        # Get all libraries
        libraries = await self.library_repo.list_all()
        logger.info(f"Found {len(libraries)} libraries to recover")

        total_vectors = 0
        recovery_details = []

        for library in libraries:
            library_stats = await self._recover_library_index(library.library_id)
            recovery_details.append(library_stats)
            total_vectors += library_stats["vectors_recovered"]

        duration = time.time() - start_time
        self._is_recovering = False
        self._recovery_complete = True

        stats = {
            "total_libraries": len(libraries),
            "total_vectors": total_vectors,
            "libraries": recovery_details,
            "duration_seconds": round(duration, 2),
        }

        logger.info(
            f"Index recovery complete: {stats['total_libraries']} libraries, "
            f"{stats['total_vectors']} vectors in {stats['duration_seconds']}s"
        )

        return stats

    async def _recover_library_index(self, library_id: LibraryId) -> dict[str, Any]:
        """Recover the vector index for a single library.

        Args:
            library_id: Library identifier

        Returns:
            Dictionary with recovery statistics for this library
        """
        import time

        start_time = time.time()

        logger.info(f"Recovering index for library {library_id}")

        # Update progress tracking
        self._recovery_progress[library_id] = {
            "status": "in_progress",
            "vectors_loaded": 0,
            "total_vectors": 0,
        }

        # Get the index instance (creates it if needed)
        index = await self.index_manager.get_index(library_id)

        # Fetch all chunks for this library (via documents join)
        chunks = await self.chunk_repo.list_by_library(library_id)

        total_chunks = len(chunks)
        self._recovery_progress[library_id]["total_vectors"] = total_chunks

        logger.info(f"Loading {total_chunks} vectors for library {library_id}")

        # Insert each vector into the index
        for i, chunk in enumerate(chunks):
            index.insert(chunk.chunk_id, chunk.vector)

            # Update progress every 1000 vectors
            if (i + 1) % 1000 == 0:
                self._recovery_progress[library_id]["vectors_loaded"] = i + 1
                logger.debug(f"Loaded {i + 1}/{total_chunks} vectors for library {library_id}")

        # Final progress update
        self._recovery_progress[library_id]["vectors_loaded"] = total_chunks
        self._recovery_progress[library_id]["status"] = "complete"

        duration = time.time() - start_time

        stats = {
            "library_id": library_id,
            "vectors_recovered": total_chunks,
            "duration_seconds": round(duration, 2),
        }

        logger.info(f"Recovered library {library_id}: {total_chunks} vectors in {duration:.2f}s")

        return stats

    def get_recovery_progress(self) -> dict[str, Any]:
        """Get current recovery progress.

        Returns:
            Dictionary with overall recovery status and per-library progress

        Example:
            >>> progress = recovery_service.get_recovery_progress()
            >>> if progress['is_recovering']:
            ...     print(f"Recovery in progress: {progress['libraries_complete']}/{progress['total_libraries']}")
        """
        libraries_complete = sum(
            1 for p in self._recovery_progress.values() if p["status"] == "complete"
        )

        return {
            "is_recovering": self._is_recovering,
            "recovery_complete": self._recovery_complete,
            "total_libraries": len(self._recovery_progress),
            "libraries_complete": libraries_complete,
            "libraries": dict(self._recovery_progress),
        }

    def is_ready(self) -> bool:
        """Check if recovery is complete and system is ready to serve traffic.

        Returns:
            True if recovery is complete, False if still warming up
        """
        return self._recovery_complete


__all__ = ["IndexRecoveryService"]
