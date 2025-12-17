"""Reader-Writer Lock implementation for concurrent access control.

This module provides a Reader-Writer Lock (RWLock) that allows multiple
concurrent readers while ensuring exclusive writer access. This is optimal
for read-heavy workloads like vector databases where searches (reads) far
outnumber inserts/deletes (writes).

Performance Characteristics:
    - Read lock acquisition: Minimal async overhead
    - Write lock acquisition: Minimal async overhead
    - No contention with concurrent reads: Zero blocking
    - Multiple concurrent readers: O(1) read acquisition when no writers

Async Safety:
    Uses Python's asyncio primitives (Condition, Lock) to provide
    correct synchronization without blocking the event loop.

Design Decisions:
    - Why RW locks over simple mutex?
      Read-heavy workload (95% searches) benefits from concurrent reads.
      Simple mutex would serialize all operations unnecessarily.

    - Why asyncio primitives over threading primitives?
      In FastAPI async applications, threading.Lock blocks the event loop.
      asyncio primitives yield control back to the event loop when waiting.

    - Why not lock-free data structures?
      Complex to implement correctly with marginal benefit.
      RW locks provide 90% of the benefit with 10% of complexity.

    - Fair scheduling:
      Prevents writer starvation by queueing writers and giving them
      priority when readers finish.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class RWLock:
    """Reader-Writer lock for concurrent access control.

    This lock allows multiple concurrent readers OR a single exclusive writer.
    Readers can acquire the lock simultaneously (no blocking between readers),
    while writers get exclusive access (block all readers and other writers).

    The implementation uses fair scheduling to prevent writer starvation:
    when a writer is waiting, new readers will wait for the writer to complete.

    Attributes:
        _readers: Number of active readers holding the lock
        _writers: Number of active writers (always 0 or 1)
        _waiting_writers: Number of writers waiting to acquire the lock
        _lock: Main lock protecting the state variables
        _read_ready: Condition variable for reader signaling
        _write_ready: Condition variable for writer signaling

    Example:
        >>> lock = RWLock()
        >>>
        >>> # Multiple coroutines can read concurrently
        >>> async with lock.read_lock():
        >>>     results = index.search(query_vector, k=10)
        >>>
        >>> # Writers get exclusive access
        >>> async with lock.write_lock():
        >>>     index.insert(chunk_id, vector)

    Async Safety:
        This class is async-safe and designed for high-concurrency asyncio scenarios.
        All internal state is protected by asyncio condition variables.
        Does not block the event loop.
    """

    def __init__(self) -> None:
        """Initialize the Reader-Writer lock.

        Creates a new RWLock with no active readers or writers.
        """
        self._readers: int = 0  # Number of active readers
        self._writers: int = 0  # Number of active writers (0 or 1)
        self._waiting_writers: int = 0  # Number of writers waiting
        self._lock: asyncio.Lock = asyncio.Lock()  # Protects state variables
        self._read_ready: asyncio.Condition = asyncio.Condition(self._lock)  # Reader condition
        self._write_ready: asyncio.Condition = asyncio.Condition(self._lock)  # Writer condition

    @asynccontextmanager
    async def read_lock(self, timeout: float | None = None) -> AsyncIterator[None]:
        """Acquire a read lock (shared access).

        Multiple coroutines can hold read locks simultaneously. However, if a
        writer is active or waiting, readers will wait to prevent writer
        starvation.

        This is an async context manager, use with the 'async with' statement.

        Args:
            timeout: Maximum time in seconds to wait for lock acquisition.
                    None (default) means wait forever.

        Yields:
            None

        Raises:
            TimeoutError: If lock cannot be acquired within the specified timeout.

        Example:
            >>> async with lock.read_lock():
            >>>     # Multiple coroutines can execute this concurrently
            >>>     data = shared_resource.read()
            >>>
            >>> # With timeout
            >>> try:
            >>>     async with lock.read_lock(timeout=5.0):
            >>>         data = shared_resource.read()
            >>> except TimeoutError:
            >>>     print("Could not acquire lock within 5 seconds")

        Async Safety:
            Multiple coroutines can acquire read locks simultaneously as long as
            no writer is active or waiting. Does not block the event loop.
        """
        acquired = await self._acquire_read(timeout=timeout)
        if not acquired:
            raise TimeoutError(f"Failed to acquire read lock within {timeout} second(s)")
        try:
            yield
        finally:
            await self._release_read()

    @asynccontextmanager
    async def write_lock(self, timeout: float | None = None) -> AsyncIterator[None]:
        """Acquire a write lock (exclusive access).

        Only one coroutine can hold a write lock at a time. Writers block all
        readers and other writers. When a writer is waiting, it gets priority
        over new readers to prevent starvation.

        This is an async context manager, use with the 'async with' statement.

        Args:
            timeout: Maximum time in seconds to wait for lock acquisition.
                    None (default) means wait forever.

        Yields:
            None

        Raises:
            TimeoutError: If lock cannot be acquired within the specified timeout.

        Example:
            >>> async with lock.write_lock():
            >>>     # Only one coroutine can execute this at a time
            >>>     shared_resource.write(data)
            >>>
            >>> # With timeout
            >>> try:
            >>>     async with lock.write_lock(timeout=5.0):
            >>>         shared_resource.write(data)
            >>> except TimeoutError:
            >>>     print("Could not acquire lock within 5 seconds")

        Async Safety:
            Provides exclusive access. No other coroutines (readers or writers)
            can hold the lock simultaneously. Does not block the event loop.
        """
        acquired = await self._acquire_write(timeout=timeout)
        if not acquired:
            raise TimeoutError(f"Failed to acquire write lock within {timeout} second(s)")
        try:
            yield
        finally:
            await self._release_write()

    async def _acquire_read(self, timeout: float | None = None) -> bool:
        """Acquire a read lock.

        Waits if:
        - A writer is active (_writers > 0)
        - Writers are waiting (_waiting_writers > 0) to prevent starvation

        Once acquired, increments the reader count.

        Args:
            timeout: Maximum time in seconds to wait. None means wait forever.

        Returns:
            True if lock acquired, False if timeout occurred.
        """
        async with self._lock:
            # Wait while a writer is active or writers are waiting
            # This prevents writer starvation
            while self._writers > 0 or self._waiting_writers > 0:
                try:
                    if timeout is not None:
                        await asyncio.wait_for(self._read_ready.wait(), timeout=timeout)
                    else:
                        await self._read_ready.wait()
                except asyncio.TimeoutError:
                    # Timeout occurred
                    return False

            self._readers += 1
            return True

    async def _release_read(self) -> None:
        """Release a read lock.

        Decrements the reader count. If this is the last reader and writers
        are waiting, notifies one waiting writer.
        """
        async with self._lock:
            self._readers -= 1

            # If we're the last reader and writers are waiting, wake one writer
            if self._readers == 0 and self._waiting_writers > 0:
                self._write_ready.notify()

    async def _acquire_write(self, timeout: float | None = None) -> bool:
        """Acquire a write lock.

        Increments the waiting writer count and waits for:
        - All readers to finish (_readers == 0)
        - Any active writer to finish (_writers == 0)

        Once acquired, sets the writer flag and decrements waiting count.

        Args:
            timeout: Maximum time in seconds to wait. None means wait forever.

        Returns:
            True if lock acquired, False if timeout occurred.
        """
        async with self._lock:
            self._waiting_writers += 1

            # Wait while readers or writers are active
            while self._readers > 0 or self._writers > 0:
                try:
                    if timeout is not None:
                        await asyncio.wait_for(self._write_ready.wait(), timeout=timeout)
                    else:
                        await self._write_ready.wait()
                except asyncio.TimeoutError:
                    # Timeout occurred - decrement waiting writer count
                    self._waiting_writers -= 1
                    return False

            self._waiting_writers -= 1
            self._writers = 1
            return True

    async def _release_write(self) -> None:
        """Release a write lock.

        Clears the writer flag and notifies all waiting readers and writers.
        Readers get priority over writers when waking up (notify_all on readers).
        """
        async with self._lock:
            self._writers = 0

            # Wake up all waiting readers (they can all proceed concurrently)
            self._read_ready.notify_all()

            # Also wake up one waiting writer (in case no readers are waiting)
            self._write_ready.notify()

    async def get_status(self) -> dict[str, int]:
        """Get the current lock status for debugging.

        Returns:
            Dictionary with reader count, writer count, and waiting writer count

        Example:
            >>> status = await lock.get_status()
            >>> print(f"Readers: {status['readers']}, Writers: {status['writers']}")
        """
        async with self._lock:
            return {
                "readers": self._readers,
                "writers": self._writers,
                "waiting_writers": self._waiting_writers,
            }


__all__ = ["RWLock"]
