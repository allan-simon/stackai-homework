"""Lock statistics with Prometheus metrics integration.

This module provides RWLock with comprehensive statistics tracking using
Prometheus metrics. Designed for Kubernetes environments where metrics
are scraped by Prometheus for monitoring and alerting.

Metrics exposed:
    - Lock acquisition counts (read/write per library)
    - Lock wait times (histogram with p50, p95, p99)
    - Lock timeout counts
    - Current active lock holders

Usage in K8s:
    1. Expose /metrics endpoint in FastAPI
    2. Configure Prometheus to scrape pods
    3. Create Grafana dashboards
    4. Set up alerts on high wait times or timeouts
"""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from typing import cast

from prometheus_client import Counter, Gauge, Histogram

from prometheus_client import REGISTRY as _REGISTRY

from .rw_lock import RWLock


def _get_or_create_counter(name: str, documentation: str, labelnames: list[str]) -> Counter:
    """Get existing counter or create new one.

    This helper prevents duplicate registration errors in testing environments
    where modules may be reloaded.
    """
    if name in _REGISTRY._names_to_collectors:
        return cast(Counter, _REGISTRY._names_to_collectors[name])
    return Counter(name, documentation, labelnames)


def _get_or_create_histogram(
    name: str, documentation: str, labelnames: list[str], buckets: tuple[float, ...]
) -> Histogram:
    """Get existing histogram or create new one.

    This helper prevents duplicate registration errors in testing environments
    where modules may be reloaded.
    """
    if name in _REGISTRY._names_to_collectors:
        return cast(Histogram, _REGISTRY._names_to_collectors[name])
    return Histogram(name, documentation, labelnames, buckets=buckets)


def _get_or_create_gauge(name: str, documentation: str, labelnames: list[str]) -> Gauge:
    """Get existing gauge or create new one.

    This helper prevents duplicate registration errors in testing environments
    where modules may be reloaded.
    """
    if name in _REGISTRY._names_to_collectors:
        return cast(Gauge, _REGISTRY._names_to_collectors[name])
    return Gauge(name, documentation, labelnames)


# Prometheus metrics - module level (singleton across all locks)
# These are automatically collected when /metrics endpoint is scraped
read_acquisitions_total = _get_or_create_counter(
    "rwlock_read_acquisitions_total",
    "Total number of read lock acquisitions",
    ["lock_name"],
)

write_acquisitions_total = _get_or_create_counter(
    "rwlock_write_acquisitions_total",
    "Total number of write lock acquisitions",
    ["lock_name"],
)

lock_wait_seconds = _get_or_create_histogram(
    "rwlock_wait_seconds",
    "Time spent waiting to acquire lock (seconds)",
    ["lock_name", "lock_type"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

lock_timeouts_total = _get_or_create_counter(
    "rwlock_timeouts_total",
    "Total number of lock acquisition timeouts",
    ["lock_name", "lock_type"],
)

current_readers = _get_or_create_gauge(
    "rwlock_current_readers",
    "Current number of active read lock holders",
    ["lock_name"],
)

current_writers = _get_or_create_gauge(
    "rwlock_current_writers",
    "Current number of active write lock holders (0 or 1)",
    ["lock_name"],
)

waiting_writers = _get_or_create_gauge(
    "rwlock_waiting_writers",
    "Current number of writers waiting to acquire lock",
    ["lock_name"],
)


class RWLockWithStats:
    """Reader-Writer Lock with Prometheus metrics integration.

    Wraps RWLock to add comprehensive statistics tracking via Prometheus metrics.
    All metrics are automatically exposed when Prometheus scrapes the /metrics endpoint.

    This is designed for Kubernetes environments where observability is critical:
    - Track lock contention per pod
    - Alert on high wait times
    - Identify performance bottlenecks
    - Capacity planning based on contention patterns

    Attributes:
        name: Unique identifier for this lock (e.g., library_id)
        _lock: Underlying RWLock instance
        _stats: In-memory statistics (complementary to Prometheus)

    Example:
        >>> lock = RWLockWithStats(name="wiki_library")
        >>>
        >>> # Read operations automatically tracked
        >>> with lock.read_lock():
        >>>     results = index.search(query)
        >>>
        >>> # Write operations automatically tracked
        >>> with lock.write_lock():
        >>>     index.insert(chunk_id, vector)
        >>>
        >>> # Get current stats
        >>> stats = lock.get_stats()
        >>> print(f"Read acquisitions: {stats['read_acquisitions']}")

    Kubernetes Integration:
        1. Add /metrics endpoint to FastAPI:
           ```python
           from prometheus_client import generate_latest, CONTENT_TYPE_LATEST

           @app.get("/metrics")
           async def metrics():
               return Response(
                   content=generate_latest(),
                   media_type=CONTENT_TYPE_LATEST
               )
           ```

        2. Configure Prometheus scrape:
           ```yaml
           - job_name: 'vectordb'
             kubernetes_sd_configs:
               - role: pod
             metrics_path: /metrics
             relabel_configs:
               - source_labels: [__meta_kubernetes_pod_label_app]
                 action: keep
                 regex: vectordb
           ```

        3. Query metrics in Prometheus:
           ```promql
           # p95 wait time per library
           histogram_quantile(0.95,
             rate(rwlock_wait_seconds_bucket[5m])
           )

           # Timeout rate
           rate(rwlock_timeouts_total[5m])
           ```
    """

    def __init__(self, name: str):
        """Initialize lock with statistics tracking.

        Args:
            name: Unique identifier for this lock (used as Prometheus label).
                 Typically library_id or similar. Must be unique across all locks.
        """
        self.name = name
        self._lock = RWLock()

        # In-memory stats (complementary to Prometheus metrics)
        self._stats: dict[str, Any] = {
            "read_acquisitions": 0,
            "write_acquisitions": 0,
            "read_timeouts": 0,
            "write_timeouts": 0,
            "total_read_wait_time_seconds": 0.0,
            "total_write_wait_time_seconds": 0.0,
        }

    @asynccontextmanager
    async def read_lock(self, timeout: float | None = None) -> AsyncIterator[None]:
        """Acquire read lock with statistics tracking.

        Args:
            timeout: Maximum time in seconds to wait. None = wait forever.

        Yields:
            None

        Raises:
            TimeoutError: If lock cannot be acquired within timeout.

        Metrics tracked:
            - rwlock_read_acquisitions_total: Incremented on successful acquisition
            - rwlock_wait_seconds: Records wait time
            - rwlock_current_readers: Incremented during hold, decremented on release
            - rwlock_timeouts_total: Incremented on timeout
        """
        start_time = time.perf_counter()

        try:
            async with self._lock.read_lock(timeout=timeout):
                # Successfully acquired - record metrics
                wait_time = time.perf_counter() - start_time
                read_acquisitions_total.labels(lock_name=self.name).inc()
                lock_wait_seconds.labels(lock_name=self.name, lock_type="read").observe(wait_time)
                current_readers.labels(lock_name=self.name).inc()

                # Update in-memory stats
                self._stats["read_acquisitions"] += 1
                self._stats["total_read_wait_time_seconds"] += wait_time

                try:
                    yield
                finally:
                    # Release - decrement current readers
                    current_readers.labels(lock_name=self.name).dec()

        except TimeoutError:
            lock_timeouts_total.labels(lock_name=self.name, lock_type="read").inc()
            self._stats["read_timeouts"] += 1
            raise

    @asynccontextmanager
    async def write_lock(self, timeout: float | None = None) -> AsyncIterator[None]:
        """Acquire write lock with statistics tracking.

        Args:
            timeout: Maximum time in seconds to wait. None = wait forever.

        Yields:
            None

        Raises:
            TimeoutError: If lock cannot be acquired within timeout.

        Metrics tracked:
            - rwlock_write_acquisitions_total: Incremented on successful acquisition
            - rwlock_wait_seconds: Records wait time
            - rwlock_current_writers: Set to 1 during hold, 0 on release
            - rwlock_timeouts_total: Incremented on timeout
        """
        start_time = time.perf_counter()

        try:
            async with self._lock.write_lock(timeout=timeout):
                # Successfully acquired - record metrics
                wait_time = time.perf_counter() - start_time
                write_acquisitions_total.labels(lock_name=self.name).inc()
                lock_wait_seconds.labels(lock_name=self.name, lock_type="write").observe(wait_time)
                current_writers.labels(lock_name=self.name).set(1)

                # Update in-memory stats
                self._stats["write_acquisitions"] += 1
                self._stats["total_write_wait_time_seconds"] += wait_time

                try:
                    yield
                finally:
                    # Release - reset current writers
                    current_writers.labels(lock_name=self.name).set(0)

        except TimeoutError:
            lock_timeouts_total.labels(lock_name=self.name, lock_type="write").inc()
            self._stats["write_timeouts"] += 1
            raise

    async def get_stats(self) -> dict[str, Any]:
        """Get in-memory statistics for this lock.

        Returns dictionary with current statistics including acquisition counts,
        timeout counts, and aggregate wait times.

        Returns:
            Dictionary with lock statistics:
                - read_acquisitions: Total successful read acquisitions
                - write_acquisitions: Total successful write acquisitions
                - read_timeouts: Total read acquisition timeouts
                - write_timeouts: Total write acquisition timeouts
                - total_read_wait_time_seconds: Sum of all read wait times
                - total_write_wait_time_seconds: Sum of all write wait times
                - avg_read_wait_time_seconds: Average read wait time
                - avg_write_wait_time_seconds: Average write wait time
                - lock_status: Current lock state (readers, writers, waiting_writers)

        Note:
            These are in-memory stats (per-pod). For aggregated metrics across
            all pods, query Prometheus metrics instead.

        Example:
            >>> stats = await lock.get_stats()
            >>> print(f"Reads: {stats['read_acquisitions']}")
            >>> print(f"Avg wait: {stats['avg_read_wait_time_seconds']}s")
        """
        # Calculate averages
        avg_read_wait = (
            self._stats["total_read_wait_time_seconds"] / self._stats["read_acquisitions"]
            if self._stats["read_acquisitions"] > 0
            else 0.0
        )
        avg_write_wait = (
            self._stats["total_write_wait_time_seconds"] / self._stats["write_acquisitions"]
            if self._stats["write_acquisitions"] > 0
            else 0.0
        )

        return {
            **self._stats,
            "avg_read_wait_time_seconds": avg_read_wait,
            "avg_write_wait_time_seconds": avg_write_wait,
            "lock_status": await self._lock.get_status(),
        }

    def reset_stats(self) -> None:
        """Reset in-memory statistics to zero.

        Note: This only resets in-memory stats. Prometheus metrics are cumulative
        and cannot be reset (by design - they should monotonically increase).

        Useful for testing or when you want to measure statistics for a specific
        time period.
        """
        self._stats = {
            "read_acquisitions": 0,
            "write_acquisitions": 0,
            "read_timeouts": 0,
            "write_timeouts": 0,
            "total_read_wait_time_seconds": 0.0,
            "total_write_wait_time_seconds": 0.0,
        }


__all__ = ["RWLockWithStats"]
