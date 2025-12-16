"""Comprehensive comparison of all three index types: Flat, IVF, and HNSW.

This benchmark compares all three indexing algorithms on the same dataset,
measuring performance, accuracy, and memory characteristics.

Run with: pytest benchmarks/compare_all_indexes.py -v -s
Or: pytest -m benchmark benchmarks/ -v -s
"""

import time
from typing import Any

import numpy as np
import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import FlatIndex, HNSWIndex, IVFIndex


@pytest.mark.benchmark
class TestAllIndexesComparison:
    """Compare FlatIndex vs IVFIndex vs HNSWIndex on 100k vectors.

    These tests are marked as 'benchmark' and not run by default in CI.
    Run explicitly with: pytest -m benchmark -v -s
    """

    # Test configuration
    N_VECTORS = 100_000
    DIMENSION = 128
    N_QUERIES = 100
    K = 10  # Number of nearest neighbors to retrieve

    # IVF configuration
    IVF_N_CLUSTERS = 256
    IVF_NPROBE = 64  # Increased from 16 for better recall at 100k scale

    # HNSW configuration
    HNSW_M = 16  # Number of connections per layer
    HNSW_EF_CONSTRUCTION = 200  # Size of dynamic candidate list during construction
    HNSW_EF_SEARCH = 200  # Increased from 50 for better recall at 100k scale

    @pytest.fixture(scope="class")
    def test_data(self) -> dict[str, Any]:
        """Generate test data: 100k vectors and 100 query vectors."""
        print(f"\n{'=' * 80}")
        print("GENERATING TEST DATA")
        print(f"{'=' * 80}")
        print(f"  Vectors: {self.N_VECTORS:,} x {self.DIMENSION} dimensions")
        print(f"  Queries: {self.N_QUERIES}")
        print(f"{'=' * 80}\n")

        # Generate random vectors with normal distribution
        np.random.seed(42)  # For reproducibility
        vectors = np.random.randn(self.N_VECTORS, self.DIMENSION).astype(np.float32)

        # Normalize vectors (common for cosine similarity)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors = vectors / norms

        # Generate query vectors (also normalized)
        queries = np.random.randn(self.N_QUERIES, self.DIMENSION).astype(np.float32)
        query_norms = np.linalg.norm(queries, axis=1, keepdims=True)
        queries = queries / query_norms

        # Create chunk IDs
        chunk_ids = [ChunkId(f"chunk-{i}") for i in range(self.N_VECTORS)]

        print(f"✓ Generated {self.N_VECTORS:,} vectors")
        print(f"✓ Generated {self.N_QUERIES} query vectors")
        print()

        return {
            "vectors": vectors,
            "queries": queries,
            "chunk_ids": chunk_ids,
        }

    def test_flat_index_performance(self, test_data: dict[str, Any]) -> None:
        """Benchmark FlatIndex (exact brute-force search)."""
        vectors = test_data["vectors"]
        queries = test_data["queries"]
        chunk_ids = test_data["chunk_ids"]

        print(f"{'=' * 80}")
        print("FLAT INDEX (Brute Force - Exact Search)")
        print(f"{'=' * 80}")
        print("Algorithm: Linear scan comparing query to all vectors")
        print("Complexity: O(n·d) search, O(1) insert")
        print("Use case: Baseline, 100% recall guarantee")
        print(f"{'=' * 80}\n")

        # === BUILD PHASE ===
        print("[1/3] Building index...")
        index = FlatIndex(dimension=self.DIMENSION)

        start_time = time.time()
        for chunk_id, vector in zip(chunk_ids, vectors):
            index.insert(chunk_id, vector.tolist())
        build_time = time.time() - start_time

        print(f"  ✓ Inserted {self.N_VECTORS:,} vectors")
        print(f"  ✓ Build time: {build_time:.2f}s ({self.N_VECTORS / build_time:.0f} vec/s)")
        print(f"  ✓ Index size: {index.size():,} vectors")

        # === SEARCH PHASE ===
        print("\n[2/3] Running search queries...")
        search_times = []
        all_results = []

        for i, query in enumerate(queries):
            start_time = time.time()
            results = index.search(query.tolist(), k=self.K)
            search_time = time.time() - start_time

            search_times.append(search_time)
            all_results.append(results)

            if (i + 1) % 25 == 0:
                print(f"  Progress: {i + 1}/{self.N_QUERIES} queries")

        # Calculate statistics
        search_times_ms = np.array(search_times) * 1000
        mean_search = np.mean(search_times_ms)
        p50_search = np.percentile(search_times_ms, 50)
        p95_search = np.percentile(search_times_ms, 95)
        p99_search = np.percentile(search_times_ms, 99)

        print(f"\n  ✓ Completed {self.N_QUERIES} searches")
        print(f"  ✓ Mean latency: {mean_search:.2f}ms")
        print(f"  ✓ p50 latency:  {p50_search:.2f}ms")
        print(f"  ✓ p95 latency:  {p95_search:.2f}ms")
        print(f"  ✓ p99 latency:  {p99_search:.2f}ms")
        print(f"  ✓ Throughput:   {1000 / mean_search:.0f} queries/s")

        # === MEMORY ESTIMATION ===
        print("\n[3/3] Memory usage estimation...")
        vector_memory = self.N_VECTORS * self.DIMENSION * 4  # float32
        metadata_memory = self.N_VECTORS * 100  # Rough estimate
        total_memory_mb = (vector_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Estimated memory: {total_memory_mb:.1f} MB")
        print(f"\n{'=' * 80}\n")

        # Store results for comparison
        self.flat_results = {
            "build_time": build_time,
            "mean_search_ms": mean_search,
            "p50_search_ms": p50_search,
            "p95_search_ms": p95_search,
            "p99_search_ms": p99_search,
            "memory_mb": total_memory_mb,
            "all_results": all_results,
        }

    def test_ivf_index_performance(self, test_data: dict[str, Any]) -> None:
        """Benchmark IVFIndex (Inverted File Index with clustering)."""
        vectors = test_data["vectors"]
        queries = test_data["queries"]
        chunk_ids = test_data["chunk_ids"]

        print(f"{'=' * 80}")
        print("IVF INDEX (Inverted File - Approximate Search)")
        print(f"{'=' * 80}")
        print(f"Algorithm: K-means clustering into {self.IVF_N_CLUSTERS} Voronoi cells")
        print("Complexity: O(d·k + m·d·k_neighbors) search")
        print(f"Parameters: n_clusters={self.IVF_N_CLUSTERS}, nprobe={self.IVF_NPROBE}")
        print("Use case: Medium-large datasets (10k-1M), 90-95% recall")
        print(f"{'=' * 80}\n")

        # === BUILD PHASE ===
        print("[1/3] Building index...")
        index = IVFIndex(dimension=self.DIMENSION, n_clusters=self.IVF_N_CLUSTERS)

        start_time = time.time()
        training_data = [(cid, vec.tolist()) for cid, vec in zip(chunk_ids, vectors)]
        index.train(training_data)
        build_time = time.time() - start_time

        print(f"  ✓ Trained with {self.N_VECTORS:,} vectors")
        print(f"  ✓ Build time: {build_time:.2f}s ({self.N_VECTORS / build_time:.0f} vec/s)")
        print(f"  ✓ Created {index.get_n_clusters()} clusters")
        print(f"  ✓ Index size: {index.size():,} vectors")

        # === SEARCH PHASE ===
        print("\n[2/3] Running search queries...")
        search_times = []
        all_results = []

        for i, query in enumerate(queries):
            start_time = time.time()
            results = index.search(query.tolist(), k=self.K, nprobe=self.IVF_NPROBE)
            search_time = time.time() - start_time

            search_times.append(search_time)
            all_results.append(results)

            if (i + 1) % 25 == 0:
                print(f"  Progress: {i + 1}/{self.N_QUERIES} queries")

        # Calculate statistics
        search_times_ms = np.array(search_times) * 1000
        mean_search = np.mean(search_times_ms)
        p50_search = np.percentile(search_times_ms, 50)
        p95_search = np.percentile(search_times_ms, 95)
        p99_search = np.percentile(search_times_ms, 99)

        print(f"\n  ✓ Completed {self.N_QUERIES} searches")
        print(f"  ✓ Mean latency: {mean_search:.2f}ms")
        print(f"  ✓ p50 latency:  {p50_search:.2f}ms")
        print(f"  ✓ p95 latency:  {p95_search:.2f}ms")
        print(f"  ✓ p99 latency:  {p99_search:.2f}ms")
        print(f"  ✓ Throughput:   {1000 / mean_search:.0f} queries/s")

        # === MEMORY ESTIMATION ===
        print("\n[3/3] Memory usage estimation...")
        vector_memory = self.N_VECTORS * self.DIMENSION * 4
        centroid_memory = self.IVF_N_CLUSTERS * self.DIMENSION * 4
        metadata_memory = self.N_VECTORS * 100
        total_memory_mb = (vector_memory + centroid_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Estimated memory: {total_memory_mb:.1f} MB")
        print(f"\n{'=' * 80}\n")

        # Store results for comparison
        self.ivf_results = {
            "build_time": build_time,
            "mean_search_ms": mean_search,
            "p50_search_ms": p50_search,
            "p95_search_ms": p95_search,
            "p99_search_ms": p99_search,
            "memory_mb": total_memory_mb,
            "all_results": all_results,
        }

    def test_hnsw_index_performance(self, test_data: dict[str, Any]) -> None:
        """Benchmark HNSWIndex (Hierarchical Navigable Small World)."""
        vectors = test_data["vectors"]
        queries = test_data["queries"]
        chunk_ids = test_data["chunk_ids"]

        print(f"{'=' * 80}")
        print("HNSW INDEX (Hierarchical Navigable Small World - Approximate Search)")
        print(f"{'=' * 80}")
        print("Algorithm: Multi-layer proximity graph with greedy search")
        print("Complexity: O(log(n)·d·ef) search, O(log(n)·d·M) insert")
        print(
            f"Parameters: M={self.HNSW_M}, ef_construction={self.HNSW_EF_CONSTRUCTION}, "
            f"ef_search={self.HNSW_EF_SEARCH}"
        )
        print("Use case: Large datasets (>100k), state-of-the-art performance")
        print(f"{'=' * 80}\n")

        # === BUILD PHASE ===
        print("[1/3] Building index...")
        index = HNSWIndex(
            dimension=self.DIMENSION,
            M=self.HNSW_M,
            ef_construction=self.HNSW_EF_CONSTRUCTION,
        )

        start_time = time.time()
        for chunk_id, vector in zip(chunk_ids, vectors):
            index.insert(chunk_id, vector.tolist())
        build_time = time.time() - start_time

        print(f"  ✓ Inserted {self.N_VECTORS:,} vectors")
        print(f"  ✓ Build time: {build_time:.2f}s ({self.N_VECTORS / build_time:.0f} vec/s)")
        print(f"  ✓ Index size: {index.size():,} vectors")

        # === SEARCH PHASE ===
        print("\n[2/3] Running search queries...")
        search_times = []
        all_results = []

        for i, query in enumerate(queries):
            start_time = time.time()
            results = index.search(query.tolist(), k=self.K, ef_search=self.HNSW_EF_SEARCH)
            search_time = time.time() - start_time

            search_times.append(search_time)
            all_results.append(results)

            if (i + 1) % 25 == 0:
                print(f"  Progress: {i + 1}/{self.N_QUERIES} queries")

        # Calculate statistics
        search_times_ms = np.array(search_times) * 1000
        mean_search = np.mean(search_times_ms)
        p50_search = np.percentile(search_times_ms, 50)
        p95_search = np.percentile(search_times_ms, 95)
        p99_search = np.percentile(search_times_ms, 99)

        print(f"\n  ✓ Completed {self.N_QUERIES} searches")
        print(f"  ✓ Mean latency: {mean_search:.2f}ms")
        print(f"  ✓ p50 latency:  {p50_search:.2f}ms")
        print(f"  ✓ p95 latency:  {p95_search:.2f}ms")
        print(f"  ✓ p99 latency:  {p99_search:.2f}ms")
        print(f"  ✓ Throughput:   {1000 / mean_search:.0f} queries/s")

        # === MEMORY ESTIMATION ===
        print("\n[3/3] Memory usage estimation...")
        vector_memory = self.N_VECTORS * self.DIMENSION * 4
        # HNSW graph memory: each node has ~M connections per layer, ~log(n) layers
        avg_layers = 1 / np.log(2)  # Expected number of layers
        graph_memory = self.N_VECTORS * self.HNSW_M * avg_layers * 8  # 8 bytes per connection
        metadata_memory = self.N_VECTORS * 100
        total_memory_mb = (vector_memory + graph_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Estimated memory: {total_memory_mb:.1f} MB")
        print(f"\n{'=' * 80}\n")

        # Store results for comparison
        self.hnsw_results = {
            "build_time": build_time,
            "mean_search_ms": mean_search,
            "p50_search_ms": p50_search,
            "p95_search_ms": p95_search,
            "p99_search_ms": p99_search,
            "memory_mb": total_memory_mb,
            "all_results": all_results,
        }

    def test_compare_all_results(self, test_data: dict[str, Any]) -> None:
        """Compare all three indexes: Flat vs IVF vs HNSW.

        This test depends on the previous three tests running first.
        """
        # Ensure previous tests have run
        required = ["flat_results", "ivf_results", "hnsw_results"]
        if not all(hasattr(self, attr) for attr in required):
            pytest.skip("Requires all three index performance tests to run first")

        flat = self.flat_results
        ivf = self.ivf_results
        hnsw = self.hnsw_results

        print(f"{'=' * 80}")
        print("COMPREHENSIVE COMPARISON: FLAT vs IVF vs HNSW")
        print(f"{'=' * 80}\n")

        # === BUILD TIME COMPARISON ===
        print("[1/4] Build Time Comparison:")
        print(f"  Flat:  {flat['build_time']:>8.2f}s")
        print(f"  IVF:   {ivf['build_time']:>8.2f}s")
        print(f"  HNSW:  {hnsw['build_time']:>8.2f}s")

        print("\n  Speedup vs Flat:")
        print(f"    IVF:  {flat['build_time'] / ivf['build_time']:.2f}x")
        print(f"    HNSW: {flat['build_time'] / hnsw['build_time']:.2f}x")

        # === SEARCH TIME COMPARISON ===
        print("\n[2/4] Search Performance Comparison:")
        print(f"  {'Metric':<12s}  {'Flat':>10s}  {'IVF':>10s}  {'HNSW':>10s}")
        print(f"  {'-' * 50}")

        metrics = [
            ("Mean", flat["mean_search_ms"], ivf["mean_search_ms"], hnsw["mean_search_ms"]),
            ("p50", flat["p50_search_ms"], ivf["p50_search_ms"], hnsw["p50_search_ms"]),
            ("p95", flat["p95_search_ms"], ivf["p95_search_ms"], hnsw["p95_search_ms"]),
            ("p99", flat["p99_search_ms"], ivf["p99_search_ms"], hnsw["p99_search_ms"]),
        ]

        for metric_name, flat_val, ivf_val, hnsw_val in metrics:
            print(
                f"  {metric_name:<12s}  {flat_val:>8.2f}ms  {ivf_val:>8.2f}ms  {hnsw_val:>8.2f}ms"
            )

        print("\n  Speedup vs Flat (Mean):")
        print(f"    IVF:  {flat['mean_search_ms'] / ivf['mean_search_ms']:>6.2f}x")
        print(f"    HNSW: {flat['mean_search_ms'] / hnsw['mean_search_ms']:>6.2f}x")

        # === RECALL COMPARISON ===
        print("\n[3/4] Recall Analysis:")
        print("  (Measuring accuracy compared to Flat's exact results)")

        # Calculate IVF recall
        ivf_recalls = []
        for flat_res, ivf_res in zip(flat["all_results"], ivf["all_results"]):
            flat_ids = set(cid for cid, _ in flat_res)
            ivf_ids = set(cid for cid, _ in ivf_res)
            if len(flat_ids) > 0:
                recall = len(flat_ids.intersection(ivf_ids)) / len(flat_ids)
                ivf_recalls.append(recall)

        # Calculate HNSW recall
        hnsw_recalls = []
        for flat_res, hnsw_res in zip(flat["all_results"], hnsw["all_results"]):
            flat_ids = set(cid for cid, _ in flat_res)
            hnsw_ids = set(cid for cid, _ in hnsw_res)
            if len(flat_ids) > 0:
                recall = len(flat_ids.intersection(hnsw_ids)) / len(flat_ids)
                hnsw_recalls.append(recall)

        ivf_mean_recall = np.mean(ivf_recalls) * 100
        hnsw_mean_recall = np.mean(hnsw_recalls) * 100

        print("\n  IVF Recall:")
        print(f"    Mean:  {ivf_mean_recall:.1f}%")
        print(f"    Min:   {np.min(ivf_recalls) * 100:.1f}%")
        print(f"    p5:    {np.percentile(ivf_recalls, 5) * 100:.1f}%")

        print("\n  HNSW Recall:")
        print(f"    Mean:  {hnsw_mean_recall:.1f}%")
        print(f"    Min:   {np.min(hnsw_recalls) * 100:.1f}%")
        print(f"    p5:    {np.percentile(hnsw_recalls, 5) * 100:.1f}%")

        # === MEMORY COMPARISON ===
        print("\n[4/4] Memory Usage Comparison:")
        print(f"  Flat:  {flat['memory_mb']:>8.1f} MB")
        print(
            f"  IVF:   {ivf['memory_mb']:>8.1f} MB  (overhead: {((ivf['memory_mb'] - flat['memory_mb']) / flat['memory_mb'] * 100):+.1f}%)"
        )
        print(
            f"  HNSW:  {hnsw['memory_mb']:>8.1f} MB  (overhead: {((hnsw['memory_mb'] - flat['memory_mb']) / flat['memory_mb'] * 100):+.1f}%)"
        )

        # === SUMMARY & RECOMMENDATIONS ===
        print(f"\n{'=' * 80}")
        print("SUMMARY & RECOMMENDATIONS")
        print(f"{'=' * 80}\n")

        ivf_speedup = flat["mean_search_ms"] / ivf["mean_search_ms"]
        hnsw_speedup = flat["mean_search_ms"] / hnsw["mean_search_ms"]

        print("Performance Summary:")
        print("  ✓ Flat:  Exact search, 100% recall, baseline performance")
        print(f"  ✓ IVF:   {ivf_speedup:.1f}x faster, {ivf_mean_recall:.1f}% recall")
        print(f"  ✓ HNSW:  {hnsw_speedup:.1f}x faster, {hnsw_mean_recall:.1f}% recall")

        print("\n📊 Recommendations:")

        # Determine best index
        if hnsw_speedup > ivf_speedup and hnsw_mean_recall >= ivf_mean_recall:
            print("  🥇 HNSW is the WINNER for this dataset!")
            print(f"     - Best speed: {hnsw_speedup:.1f}x faster than Flat")
            print(f"     - Excellent recall: {hnsw_mean_recall:.1f}%")
            print("     - Best choice for large-scale production use")
        elif ivf_speedup > 3 and ivf_mean_recall > 90:
            print("  🥇 IVF is the WINNER for this dataset!")
            print(f"     - Great speedup: {ivf_speedup:.1f}x faster than Flat")
            print(f"     - Excellent recall: {ivf_mean_recall:.1f}%")
            print("     - Simpler than HNSW, easier to tune")
        else:
            print("  💡 Consider your use case:")
            print("     - Need 100% accuracy? → Use Flat")
            print("     - Need speed with good accuracy? → Tune IVF or HNSW parameters")

        print("\n📈 Trade-off Analysis:")
        print("  Flat:  Simplest, slowest, 100% accurate")
        print("  IVF:   Moderate complexity, moderate speed, good accuracy")
        print("  HNSW:  Most complex, fastest, excellent accuracy")

        print(f"\n{'=' * 80}\n")

        # === ASSERTIONS ===
        # Both approximate indexes should be faster
        assert ivf_speedup > 1.5, f"IVF should be faster, got {ivf_speedup:.2f}x"
        assert hnsw_speedup > 1.5, f"HNSW should be faster, got {hnsw_speedup:.2f}x"

        # Both should maintain reasonable recall
        assert ivf_mean_recall > 70, f"IVF recall too low: {ivf_mean_recall:.1f}%"
        assert hnsw_mean_recall > 70, f"HNSW recall too low: {hnsw_mean_recall:.1f}%"


@pytest.mark.benchmark
def test_benchmark_instructions() -> None:
    """Instructions for running benchmarks.

    This test always passes and serves as documentation.
    """
    print("\n" + "=" * 80)
    print("BENCHMARK INSTRUCTIONS")
    print("=" * 80)
    print("\n📊 This directory contains comprehensive index benchmarks.")
    print("\n🏃 To run all benchmarks:")
    print("  pytest -m benchmark benchmarks/ -v -s")
    print("\n⚠️  Note: Benchmarks test 100k vectors and take ~1-2 minutes")
    print("\n🚫 To skip benchmarks in CI:")
    print('  pytest -m "not benchmark" tests/')
    print("\n📝 Available benchmarks:")
    print("  • compare_all_indexes.py - Compare Flat vs IVF vs HNSW")
    print("=" * 80 + "\n")
