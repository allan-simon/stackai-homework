"""Concurrency primitives for thread-safe vector database operations.

This module provides synchronization primitives for managing concurrent access
to in-memory vector indexes. The primary component is the RWLock (Reader-Writer Lock),
which enables multiple concurrent readers while ensuring exclusive writer access.

Key Components:
    RWLock: Reader-Writer lock for high-performance concurrent reads

Usage:
    >>> from vectordb.concurrency import RWLock
    >>> lock = RWLock()
    >>>
    >>> # Multiple readers can acquire the lock simultaneously
    >>> with lock.read_lock():
    >>>     # Perform read operation
    >>>     results = index.search(query)
    >>>
    >>> # Writers get exclusive access
    >>> with lock.write_lock():
    >>>     # Perform write operation
    >>>     index.insert(vector_id, vector)
"""

from .lock_stats import RWLockWithStats
from .rw_lock import RWLock

__all__ = ["RWLock", "RWLockWithStats"]
