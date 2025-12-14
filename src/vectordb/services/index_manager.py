"""Index manager for managing vector index instances per library.

This module provides a centralized manager for creating, caching, and accessing
vector indexes for each library. It handles lazy initialization and provides
methods to manage the lifecycle of index instances.

The IndexManager wraps each VectorIndex in a LibraryIndex (thread-safe wrapper
with RWLock) to enable concurrent read operations while ensuring exclusive write
access.
"""

import logging
from threading import Lock
from typing import Any

from ..concurrency import LibraryIndex
from ..domain.exceptions import ResourceNotFoundError
from ..domain.models.library import Library
from ..domain.types import LibraryId
from ..indexing import create_index
from ..repositories.library import LibraryRepository

logger = logging.getLogger(__name__)


class IndexManager:
    """Manager for vector index instances with thread-safe concurrent access.

    This class maintains a cache of LibraryIndex instances (thread-safe wrappers),
    one per library. Indexes are created lazily on first access and cached in
    memory for subsequent operations.

    The IndexManager is responsible for:
    - Creating LibraryIndex instances (thread-safe wrappers with RWLock)
    - Caching indexes to avoid repeated instantiation
    - Providing thread-safe access to indexes
    - Managing index lifecycle (create, get, remove, clear)

    Thread Safety:
    - Cache protection: Simple lock protects the _indexes cache itself
    - Index operations: Each LibraryIndex has its own RWLock for concurrent reads
    - Per-library granularity: Different libraries don't block each other

    This two-level locking strategy provides:
    1. Fast cache lookups (simple lock, held briefly)
    2. Concurrent searches within a library (LibraryIndex RWLock)
    3. Scalability across libraries (independent locks)

    Attributes:
        _library_repo: Repository for fetching library metadata
        _indexes: Cache mapping library_id -> LibraryIndex instance
        _lock: Lock for thread-safe access to the cache
        _is_warming_up: Flag indicating if recovery is in progress
    """

    def __init__(self, library_repository: LibraryRepository):
        """Initialize the index manager.

        Args:
            library_repository: Repository for fetching library metadata
        """
        self._library_repo = library_repository
        self._indexes: dict[LibraryId, LibraryIndex] = {}
        self._lock = Lock()
        self._is_warming_up = True  # Start in warm-up state until recovery completes

    async def get_index(self, library_id: LibraryId) -> LibraryIndex:
        """Get or create a thread-safe index for a library.

        This method implements lazy initialization: if an index doesn't exist
        in the cache, it fetches the library metadata and creates a LibraryIndex
        (thread-safe wrapper with RWLock).

        Args:
            library_id: Library identifier

        Returns:
            LibraryIndex instance for the library (thread-safe with RWLock)

        Raises:
            ResourceNotFoundError: If library does not exist

        Example:
            >>> index = await index_manager.get_index("lib-123")
            >>> # Multiple threads can search concurrently
            >>> results = index.search(query_vector, k=10)
        """
        # Fast path: check cache without lock (read-only check)
        if library_id in self._indexes:
            logger.debug(f"Cache hit for library {library_id}")
            return self._indexes[library_id]

        # Slow path: acquire lock and create index
        with self._lock:
            # Double-check: another thread might have created it
            if library_id in self._indexes:
                logger.debug(f"Cache hit after lock acquisition for library {library_id}")
                return self._indexes[library_id]

            # Fetch library metadata
            library = await self._library_repo.get_by_id(library_id)
            if library is None:
                raise ResourceNotFoundError("Library", library_id)

            # Create VectorIndex
            logger.info(
                f"Creating index for library {library_id}: "
                f"type={library.index_type}, dimension={library.vector_dimension}"
            )
            vector_index = create_index(
                index_type=library.index_type,
                dimension=library.vector_dimension,
                config=library.index_config,
            )

            # Wrap in LibraryIndex for thread-safe concurrent access
            library_index = LibraryIndex(vector_index, library_id=library_id)
            self._indexes[library_id] = library_index
            return library_index

    async def create_index_for_library(self, library: Library) -> LibraryIndex:
        """Create a new thread-safe index instance for a library.

        This method creates a new LibraryIndex (thread-safe wrapper) and adds it
        to the cache. It's typically called when a library is first created or
        when an index needs to be rebuilt.

        Args:
            library: Library domain model with index configuration

        Returns:
            Newly created LibraryIndex instance (thread-safe with RWLock)

        Example:
            >>> library = Library.create(name="docs", vector_dimension=768, index_type="hnsw")
            >>> index = await index_manager.create_index_for_library(library)
        """
        with self._lock:
            logger.info(
                f"Creating new index for library {library.library_id}: "
                f"type={library.index_type}, dimension={library.vector_dimension}"
            )
            vector_index = create_index(
                index_type=library.index_type,
                dimension=library.vector_dimension,
                config=library.index_config,
            )
            # Wrap in LibraryIndex for thread-safe concurrent access
            library_index = LibraryIndex(vector_index, library_id=library.library_id)
            self._indexes[library.library_id] = library_index
            return library_index

    def remove_index(self, library_id: LibraryId) -> bool:
        """Remove an index from the cache.

        This method removes the index from memory. It's typically called when
        a library is deleted or when the index needs to be rebuilt.

        Args:
            library_id: Library identifier

        Returns:
            True if the index was found and removed, False otherwise

        Example:
            >>> removed = index_manager.remove_index("lib-123")
            >>> if removed:
            >>>     print("Index removed from cache")
        """
        with self._lock:
            if library_id in self._indexes:
                del self._indexes[library_id]
                logger.info(f"Removed index for library {library_id} from cache")
                return True
            logger.debug(f"No cached index found for library {library_id}")
            return False

    async def rebuild_index(self, library_id: LibraryId) -> LibraryIndex:
        """Rebuild an index by removing and recreating it.

        This method is useful when index configuration changes or when
        the index needs to be reset. The old index is removed and a new
        LibraryIndex (thread-safe wrapper) is created.

        Args:
            library_id: Library identifier

        Returns:
            Newly rebuilt LibraryIndex instance (thread-safe with RWLock)

        Raises:
            ResourceNotFoundError: If library does not exist

        Example:
            >>> # After changing index configuration
            >>> new_index = await index_manager.rebuild_index("lib-123")
        """
        # Remove existing index
        self.remove_index(library_id)

        # Recreate from library metadata
        library = await self._library_repo.get_by_id(library_id)
        if library is None:
            raise ResourceNotFoundError("Library", library_id)

        logger.info(f"Rebuilding index for library {library_id}")
        return await self.create_index_for_library(library)

    def get_cached_libraries(self) -> list[LibraryId]:
        """Get list of library IDs that have cached indexes.

        Returns:
            List of library IDs with cached indexes

        Example:
            >>> cached = index_manager.get_cached_libraries()
            >>> print(f"Indexes cached for {len(cached)} libraries")
        """
        with self._lock:
            return list(self._indexes.keys())

    def clear_cache(self) -> int:
        """Clear all cached indexes.

        This method removes all indexes from memory. Useful for testing
        or when a full reset is needed.

        Returns:
            Number of indexes that were cleared

        Example:
            >>> count = index_manager.clear_cache()
            >>> print(f"Cleared {count} indexes from cache")
        """
        with self._lock:
            count = len(self._indexes)
            self._indexes.clear()
            logger.info(f"Cleared {count} indexes from cache")
            return count

    def get_index_info(self, library_id: LibraryId) -> dict[str, Any] | None:
        """Get information about a cached index.

        Args:
            library_id: Library identifier

        Returns:
            Dictionary with index information (size, dimension, lock status) or None if not cached

        Example:
            >>> info = index_manager.get_index_info("lib-123")
            >>> if info:
            >>>     print(f"Index has {info['size']} vectors")
            >>>     print(f"Active readers: {info['lock_status']['readers']}")
        """
        with self._lock:
            if library_id not in self._indexes:
                return None

            library_index = self._indexes[library_id]
            return {
                "library_id": library_id,
                "size": library_index.size(),
                "dimension": library_index.dimension(),
                "cached": True,
                "lock_status": library_index.get_lock_status(),
            }

    def is_warming_up(self) -> bool:
        """Check if the index manager is in warm-up state.

        Returns:
            True if warming up (recovery in progress), False if ready

        Example:
            >>> if index_manager.is_warming_up():
            ...     print("System warming up, please wait...")
        """
        return self._is_warming_up

    def mark_ready(self) -> None:
        """Mark the index manager as ready (warm-up complete).

        This method is called by the recovery service once all indexes
        have been rebuilt from SQLite.

        Example:
            >>> # After recovery completes
            >>> index_manager.mark_ready()
        """
        logger.info("Index manager marked as ready - warm-up complete")
        self._is_warming_up = False


__all__ = ["IndexManager"]
