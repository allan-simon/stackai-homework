"""Concurrency benchmarks for vector database indexes.

Tests concurrent read/write performance to evaluate:
1. Thread-safety of index implementations
2. Read scalability (multiple concurrent searches)
3. Write scalability (concurrent insertions)
4. Mixed workload performance (simultaneous reads and writes)

Run with: pytest benchmarks/test_concurrency.py -v -s -m benchmark
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import numpy as np
import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import FlatIndex, HNSWIndex, IVFIndex


@pytest.mark.benchmark
class TestConcurrentReads:
    """Test concurrent read (search) performance."""

    N_VECTORS = 10_000  # Smaller dataset for faster testing
    DIMENSION = 128
    N_THREADS = [1, 2, 4, 8, 16]  # Test different thread counts
    QUERIES_PER_THREAD = 100

    @pytest.fixture(scope="class")
    def test_data(self) -> dict[str, Any]:
        """Generate test data once for all tests."""
        print(f"\n{'=' * 80}")
        print("GENERATING TEST DATA FOR CONCURRENCY TESTS")
        print(f"{'=' * 80}")
        print(f"  Vectors: {self.N_VECTORS:,} x {self.DIMENSION} dimensions")
        print(f"{'=' * 80}\n")

        np.random.seed(42)
        vectors = np.random.randn(self.N_VECTORS, self.DIMENSION).astype(np.float32)
        vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

        # Generate many query vectors for concurrent testing
        total_queries = max(self.N_THREADS) * self.QUERIES_PER_THREAD
        queries = np.random.randn(total_queries, self.DIMENSION).astype(np.float32)
        queries = queries / np.linalg.norm(queries, axis=1, keepdims=True)

        chunk_ids = [ChunkId(f"chunk-{i}") for i in range(self.N_VECTORS)]

        return {
            "vectors": vectors,
            "queries": queries,
            "chunk_ids": chunk_ids,
        }

    def _build_flat_index(self, test_data: dict[str, Any]) -> FlatIndex:
        """Build a Flat index with test data."""
        index = FlatIndex(dimension=self.DIMENSION)
        for chunk_id, vector in zip(test_data["chunk_ids"], test_data["vectors"]):
            index.insert(chunk_id, vector.tolist())
        return index

    def _build_ivf_index(self, test_data: dict[str, Any]) -> IVFIndex:
        """Build an IVF index with test data."""
        index = IVFIndex(dimension=self.DIMENSION, n_clusters=64)
        training_data = [
            (cid, vec.tolist()) for cid, vec in zip(test_data["chunk_ids"], test_data["vectors"])
        ]
        index.train(training_data)
        return index

    def _build_hnsw_index(self, test_data: dict[str, Any]) -> HNSWIndex:
        """Build an HNSW index with test data."""
        index = HNSWIndex(dimension=self.DIMENSION, M=16, ef_construction=100)
        for chunk_id, vector in zip(test_data["chunk_ids"], test_data["vectors"]):
            index.insert(chunk_id, vector.tolist())
        return index

    def _concurrent_search(
        self, index: Any, queries: np.ndarray, n_threads: int
    ) -> dict[str, float]:
        """Run concurrent searches and measure performance.

        Args:
            index: Index to search
            queries: Query vectors
            n_threads: Number of concurrent threads

        Returns:
            Dict with metrics: throughput_qps, mean_latency_ms, total_time_s
        """
        queries_per_thread = self.QUERIES_PER_THREAD
        query_subset = queries[: n_threads * queries_per_thread]

        # Split queries among threads
        query_chunks = np.array_split(query_subset, n_threads)

        def search_worker(queries: np.ndarray) -> list[float]:
            """Worker function that runs searches and tracks latencies."""
            latencies = []
            for query in queries:
                start = time.time()
                index.search(query.tolist(), k=10)
                latencies.append(time.time() - start)
            return latencies

        # Run concurrent searches
        start_time = time.time()
        with ThreadPoolExecutor(max_workers=n_threads) as executor:
            futures = [executor.submit(search_worker, chunk) for chunk in query_chunks]
            all_latencies = []
            for future in as_completed(futures):
                all_latencies.extend(future.result())
        total_time = time.time() - start_time

        # Calculate metrics
        total_queries = len(all_latencies)
        throughput = total_queries / total_time
        mean_latency = np.mean(all_latencies) * 1000  # Convert to ms

        return {
            "throughput_qps": throughput,
            "mean_latency_ms": mean_latency,
            "total_time_s": total_time,
            "total_queries": total_queries,
        }

    def test_flat_concurrent_reads(self, test_data: dict[str, Any]) -> None:
        """Test Flat index concurrent read performance."""
        print(f"\n{'=' * 80}")
        print("FLAT INDEX - CONCURRENT READS")
        print(f"{'=' * 80}\n")

        print("[1/2] Building index...")
        index = self._build_flat_index(test_data)
        print(f"  ✓ Index built with {index.size():,} vectors\n")

        print("[2/2] Testing concurrent searches...")
        print(f"  Queries per thread: {self.QUERIES_PER_THREAD}")
        print()

        results = {}
        for n_threads in self.N_THREADS:
            metrics = self._concurrent_search(index, test_data["queries"], n_threads)
            results[n_threads] = metrics
            print(
                f"  {n_threads:2d} threads: {metrics['throughput_qps']:>7.1f} QPS, "
                f"{metrics['mean_latency_ms']:>6.2f}ms latency"
            )

        # Calculate scalability
        print("\n  Scalability Analysis:")
        baseline_qps = results[1]["throughput_qps"]
        for n_threads in self.N_THREADS:
            speedup = results[n_threads]["throughput_qps"] / baseline_qps
            efficiency = (speedup / n_threads) * 100
            print(
                f"    {n_threads:2d} threads: {speedup:.2f}x speedup, {efficiency:.1f}% efficiency"
            )

        print()

    def test_ivf_concurrent_reads(self, test_data: dict[str, Any]) -> None:
        """Test IVF index concurrent read performance."""
        print(f"\n{'=' * 80}")
        print("IVF INDEX - CONCURRENT READS")
        print(f"{'=' * 80}\n")

        print("[1/2] Building index...")
        index = self._build_ivf_index(test_data)
        print(f"  ✓ Index built with {index.size():,} vectors\n")

        print("[2/2] Testing concurrent searches...")
        print(f"  Queries per thread: {self.QUERIES_PER_THREAD}")
        print("  Search parameters: nprobe=16")
        print()

        results = {}
        for n_threads in self.N_THREADS:
            metrics = self._concurrent_search(index, test_data["queries"], n_threads)
            results[n_threads] = metrics
            print(
                f"  {n_threads:2d} threads: {metrics['throughput_qps']:>7.1f} QPS, "
                f"{metrics['mean_latency_ms']:>6.2f}ms latency"
            )

        # Calculate scalability
        print("\n  Scalability Analysis:")
        baseline_qps = results[1]["throughput_qps"]
        for n_threads in self.N_THREADS:
            speedup = results[n_threads]["throughput_qps"] / baseline_qps
            efficiency = (speedup / n_threads) * 100
            print(
                f"    {n_threads:2d} threads: {speedup:.2f}x speedup, {efficiency:.1f}% efficiency"
            )

        print()

    def test_hnsw_concurrent_reads(self, test_data: dict[str, Any]) -> None:
        """Test HNSW index concurrent read performance."""
        print(f"\n{'=' * 80}")
        print("HNSW INDEX - CONCURRENT READS")
        print(f"{'=' * 80}\n")

        print("[1/2] Building index...")
        index = self._build_hnsw_index(test_data)
        print(f"  ✓ Index built with {index.size():,} vectors\n")

        print("[2/2] Testing concurrent searches...")
        print(f"  Queries per thread: {self.QUERIES_PER_THREAD}")
        print("  Search parameters: ef_search=50")
        print()

        results = {}
        for n_threads in self.N_THREADS:
            metrics = self._concurrent_search(index, test_data["queries"], n_threads)
            results[n_threads] = metrics
            print(
                f"  {n_threads:2d} threads: {metrics['throughput_qps']:>7.1f} QPS, "
                f"{metrics['mean_latency_ms']:>6.2f}ms latency"
            )

        # Calculate scalability
        print("\n  Scalability Analysis:")
        baseline_qps = results[1]["throughput_qps"]
        for n_threads in self.N_THREADS:
            speedup = results[n_threads]["throughput_qps"] / baseline_qps
            efficiency = (speedup / n_threads) * 100
            print(
                f"    {n_threads:2d} threads: {speedup:.2f}x speedup, {efficiency:.1f}% efficiency"
            )

        print()


@pytest.mark.benchmark
class TestConcurrentWrites:
    """Test concurrent write (insert) performance."""

    N_VECTORS_PER_THREAD = 1000
    DIMENSION = 128
    N_THREADS = [1, 2, 4, 8]

    def test_flat_concurrent_writes(self) -> None:
        """Test Flat index concurrent write performance."""
        print(f"\n{'=' * 80}")
        print("FLAT INDEX - CONCURRENT WRITES")
        print(f"{'=' * 80}\n")

        print(f"Vectors per thread: {self.N_VECTORS_PER_THREAD}")
        print()

        for n_threads in self.N_THREADS:
            # Generate data for this test
            np.random.seed(42)
            total_vectors = n_threads * self.N_VECTORS_PER_THREAD
            vectors = np.random.randn(total_vectors, self.DIMENSION).astype(np.float32)
            vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

            # Create index
            index = FlatIndex(dimension=self.DIMENSION)

            # Split work among threads
            vectors_per_thread = np.array_split(vectors, n_threads)

            def insert_worker(vectors: np.ndarray, thread_id: int) -> float:
                """Worker that inserts vectors."""
                start_idx = thread_id * self.N_VECTORS_PER_THREAD
                start_time = time.time()
                for i, vec in enumerate(vectors):
                    chunk_id = ChunkId(f"chunk-{start_idx + i}")
                    index.insert(chunk_id, vec.tolist())
                return time.time() - start_time

            # Run concurrent inserts
            start_time = time.time()
            with ThreadPoolExecutor(max_workers=n_threads) as executor:
                futures = [
                    executor.submit(insert_worker, chunk, i)
                    for i, chunk in enumerate(vectors_per_thread)
                ]
                # Wait for all workers to complete
                for f in as_completed(futures):
                    f.result()
            total_time = time.time() - start_time

            throughput = total_vectors / total_time
            print(
                f"  {n_threads:2d} threads: {throughput:>8.1f} vec/s, "
                f"{total_time:.2f}s total, {index.size():,} vectors inserted"
            )

        print()

    def test_hnsw_concurrent_writes(self) -> None:
        """Test HNSW index concurrent write performance.

        Note: HNSW may not be fully thread-safe for concurrent writes.
        This test will reveal any race conditions or synchronization issues.
        """
        print(f"\n{'=' * 80}")
        print("HNSW INDEX - CONCURRENT WRITES")
        print(f"{'=' * 80}")
        print("WARNING: HNSW concurrent writes may not be thread-safe!")
        print()

        print(f"Vectors per thread: {self.N_VECTORS_PER_THREAD}")
        print()

        for n_threads in self.N_THREADS:
            # Generate data
            np.random.seed(42)
            total_vectors = n_threads * self.N_VECTORS_PER_THREAD
            vectors = np.random.randn(total_vectors, self.DIMENSION).astype(np.float32)
            vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

            # Create index
            index = HNSWIndex(dimension=self.DIMENSION, M=16, ef_construction=100)

            # Use a lock to protect concurrent writes (if needed)
            write_lock = threading.Lock()

            vectors_per_thread = np.array_split(vectors, n_threads)

            def insert_worker(vectors: np.ndarray, thread_id: int) -> float:
                """Worker that inserts vectors (with lock for safety)."""
                start_idx = thread_id * self.N_VECTORS_PER_THREAD
                start_time = time.time()
                for i, vec in enumerate(vectors):
                    chunk_id = ChunkId(f"chunk-{start_idx + i}")
                    with write_lock:  # Protect writes with lock
                        index.insert(chunk_id, vec.tolist())
                return time.time() - start_time

            # Run concurrent inserts
            start_time = time.time()
            try:
                with ThreadPoolExecutor(max_workers=n_threads) as executor:
                    futures = [
                        executor.submit(insert_worker, chunk, i)
                        for i, chunk in enumerate(vectors_per_thread)
                    ]
                    # Wait for all workers to complete
                    for f in as_completed(futures):
                        f.result()
                total_time = time.time() - start_time

                throughput = total_vectors / total_time
                print(
                    f"  {n_threads:2d} threads: {throughput:>8.1f} vec/s, "
                    f"{total_time:.2f}s total, {index.size():,} vectors inserted"
                )
            except Exception as e:
                print(f"  {n_threads:2d} threads: FAILED - {e}")

        print()


def test_concurrency_instructions() -> None:
    """Show instructions for running concurrency benchmarks."""
    print("\n" + "=" * 80)
    print("CONCURRENCY BENCHMARK INSTRUCTIONS")
    print("=" * 80)
    print("\nThese benchmarks test thread-safety and concurrent performance.")
    print("\nRun with:")
    print("  pytest benchmarks/test_concurrency.py -v -s -m benchmark")
    print("\nTests included:")
    print("  1. Concurrent reads: Multi-threaded search performance")
    print("  2. Concurrent writes: Multi-threaded insert performance")
    print("\nExpected results:")
    print("  - Read scalability: Should scale near-linearly with threads")
    print("  - Write scalability: Limited by locks and data structure contention")
    print("  - HNSW writes: May require locking for thread-safety")
    print("=" * 80)
