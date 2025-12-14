"""Concurrency primitives for thread-safe vector database operations.

This module provides synchronization primitives for managing concurrent access
to in-memory vector indexes. The primary components are:
    - RWLock: Reader-Writer lock for high-performance concurrent reads
    - LibraryIndex: Thread-safe wrapper for vector indexes using RWLock

Key Components:
    RWLock: Reader-Writer lock for high-performance concurrent reads
    LibraryIndex: Thread-safe wrapper for vector indexes with concurrent read support
    RWLockWithStats: RWLock with statistics tracking for monitoring

Usage:
    >>> from vectordb.concurrency import RWLock, LibraryIndex
    >>> from vectordb.indexing import FlatIndex
    >>>
    >>> # Create thread-safe index wrapper
    >>> flat_index = FlatIndex(dimension=768)
    >>> library_index = LibraryIndex(flat_index, library_id="lib-123")
    >>>
    >>> # Multiple threads can search concurrently
    >>> results = library_index.search(query_vector, k=10)
    >>>
    >>> # Inserts are serialized with exclusive access
    >>> library_index.insert(chunk_id, vector)
"""

from .library_index import LibraryIndex
from .lock_stats import RWLockWithStats
from .rw_lock import RWLock

__all__ = ["RWLock", "RWLockWithStats", "LibraryIndex"]
