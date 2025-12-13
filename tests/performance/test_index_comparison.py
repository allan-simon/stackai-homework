"""Performance comparison tests for vector indexes.

This module contains stress tests that compare performance characteristics
of different index types. These tests are not run by default due to their
computational expense.

Run with: pytest -m stress tests/performance/
"""

import time
from typing import Any

import numpy as np
import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import FlatIndex, IVFIndex


@pytest.mark.stress
class TestIndexComparison100k:
    """Compare FlatIndex vs IVFIndex performance on 100k vectors.

    These tests are marked as 'stress' and not run by default.
    Run explicitly with: pytest -m stress
    """

    # Test configuration
    N_VECTORS = 100_000
    DIMENSION = 128
    N_QUERIES = 100
    K = 10  # Number of nearest neighbors to retrieve

    # IVF configuration
    N_CLUSTERS = 256
    NPROBE = 16

    @pytest.fixture(scope="class")
    def test_data(self) -> dict[str, Any]:
        """Generate test data: 100k vectors and 100 query vectors."""
        print(f"\n{'=' * 70}")
        print(f"Generating test data: {self.N_VECTORS:,} vectors x {self.DIMENSION} dimensions")
        print(f"{'=' * 70}")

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
        """Benchmark FlatIndex on 100k vectors."""
        vectors = test_data["vectors"]
        queries = test_data["queries"]
        chunk_ids = test_data["chunk_ids"]

        print(f"{'=' * 70}")
        print("FLAT INDEX PERFORMANCE")
        print(f"{'=' * 70}")

        # === BUILD PHASE ===
        print("\n[1/3] Building index...")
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
        # FlatIndex stores: vectors (n * d * 4 bytes) + metadata
        vector_memory = self.N_VECTORS * self.DIMENSION * 4  # float32
        metadata_memory = self.N_VECTORS * 100  # Rough estimate for IDs and mappings
        total_memory_mb = (vector_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Estimated memory: {total_memory_mb:.1f} MB")

        print(f"\n{'=' * 70}\n")

        # Store results for comparison
        self.flat_results = {
            "build_time": build_time,
            "mean_search_ms": mean_search,
            "p95_search_ms": p95_search,
            "p99_search_ms": p99_search,
            "memory_mb": total_memory_mb,
            "all_results": all_results,
        }

    def test_ivf_index_performance(self, test_data: dict[str, Any]) -> None:
        """Benchmark IVFIndex on 100k vectors."""
        vectors = test_data["vectors"]
        queries = test_data["queries"]
        chunk_ids = test_data["chunk_ids"]

        print(f"{'=' * 70}")
        print(f"IVF INDEX PERFORMANCE (k={self.N_CLUSTERS}, nprobe={self.NPROBE})")
        print(f"{'=' * 70}")

        # === BUILD PHASE ===
        print("\n[1/3] Building index...")
        index = IVFIndex(dimension=self.DIMENSION, n_clusters=self.N_CLUSTERS)

        start_time = time.time()
        # Train with all vectors (IVF requires training)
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
            results = index.search(query.tolist(), k=self.K, nprobe=self.NPROBE)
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
        # IVF stores: vectors (n * d * 4 bytes) + centroids (k * d * 4 bytes) + metadata
        vector_memory = self.N_VECTORS * self.DIMENSION * 4
        centroid_memory = self.N_CLUSTERS * self.DIMENSION * 4
        metadata_memory = self.N_VECTORS * 100  # Rough estimate
        total_memory_mb = (vector_memory + centroid_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Estimated memory: {total_memory_mb:.1f} MB")

        print(f"\n{'=' * 70}\n")

        # Store results for comparison
        self.ivf_results = {
            "build_time": build_time,
            "mean_search_ms": mean_search,
            "p95_search_ms": p95_search,
            "p99_search_ms": p99_search,
            "memory_mb": total_memory_mb,
            "all_results": all_results,
        }

    def test_compare_results(self, test_data: dict[str, Any]) -> None:
        """Compare FlatIndex vs IVFIndex results.

        This test depends on the previous two tests running first.
        """
        # Ensure previous tests have run
        if not hasattr(self, "flat_results") or not hasattr(self, "ivf_results"):
            pytest.skip("Requires flat_index and ivf_index performance tests to run first")

        flat = self.flat_results
        ivf = self.ivf_results

        print(f"{'=' * 70}")
        print("COMPARISON: FLAT vs IVF")
        print(f"{'=' * 70}\n")

        # === BUILD TIME COMPARISON ===
        print("[1/3] Build Time:")
        print(f"  Flat:  {flat['build_time']:.2f}s")
        print(f"  IVF:   {ivf['build_time']:.2f}s")
        speedup = flat["build_time"] / ivf["build_time"]
        if speedup > 1:
            print(f"  → IVF is {speedup:.2f}x FASTER at building")
        else:
            print(f"  → Flat is {1/speedup:.2f}x FASTER at building")

        # === SEARCH TIME COMPARISON ===
        print("\n[2/3] Search Performance:")
        print("  Metric        Flat        IVF         Speedup")
        print(f"  {'-' * 55}")

        metrics = [
            ("Mean", flat["mean_search_ms"], ivf["mean_search_ms"]),
            ("p95", flat["p95_search_ms"], ivf["p95_search_ms"]),
            ("p99", flat["p99_search_ms"], ivf["p99_search_ms"]),
        ]

        for metric_name, flat_val, ivf_val in metrics:
            speedup = flat_val / ivf_val
            print(
                f"  {metric_name:<12s}  {flat_val:>7.2f}ms  {ivf_val:>7.2f}ms  "
                f"{speedup:>6.2f}x {'🚀' if speedup > 1.5 else '✓'}"
            )

        # === RECALL COMPARISON ===
        print("\n[3/3] Recall Analysis:")
        print("  (Measuring how many IVF results match Flat's exact results)")

        recalls = []
        for flat_res, ivf_res in zip(flat["all_results"], ivf["all_results"]):
            # Get chunk IDs from results
            flat_ids = set(cid for cid, _ in flat_res)
            ivf_ids = set(cid for cid, _ in ivf_res)

            # Calculate recall: how many of IVF's results are in Flat's results
            if len(flat_ids) > 0:
                recall = len(flat_ids.intersection(ivf_ids)) / len(flat_ids)
                recalls.append(recall)

        mean_recall = np.mean(recalls) * 100
        min_recall = np.min(recalls) * 100
        p5_recall = np.percentile(recalls, 5) * 100

        print(f"  ✓ Mean recall: {mean_recall:.1f}%")
        print(f"  ✓ Min recall:  {min_recall:.1f}%")
        print(f"  ✓ p5 recall:   {p5_recall:.1f}%")

        if mean_recall >= 90:
            print(f"  → Excellent recall! IVF finds {mean_recall:.1f}% of exact results")
        elif mean_recall >= 80:
            print(f"  → Good recall! IVF finds {mean_recall:.1f}% of exact results")
        else:
            print("  ⚠ Consider increasing nprobe for better recall")

        # === MEMORY COMPARISON ===
        print("\n[4/4] Memory Usage:")
        print(f"  Flat: {flat['memory_mb']:.1f} MB")
        print(f"  IVF:  {ivf['memory_mb']:.1f} MB")
        overhead = ((ivf["memory_mb"] - flat["memory_mb"]) / flat["memory_mb"]) * 100
        print(f"  → IVF overhead: {overhead:+.1f}%")

        # === SUMMARY ===
        print(f"\n{'=' * 70}")
        print("SUMMARY")
        print(f"{'=' * 70}")

        search_speedup = flat["mean_search_ms"] / ivf["mean_search_ms"]
        print(f"✓ IVF provides {search_speedup:.1f}x search speedup")
        print(f"✓ With {mean_recall:.1f}% recall (finds {mean_recall:.1f}% of exact results)")
        print(f"✓ Memory overhead: {overhead:+.1f}%")

        if search_speedup > 3 and mean_recall > 90:
            print("\n🎯 RECOMMENDATION: Use IVF for this dataset!")
            print("   Great speedup with minimal loss in accuracy.")
        elif search_speedup > 2 and mean_recall > 85:
            print("\n👍 RECOMMENDATION: IVF is a good choice for this dataset.")
            print("   Consider tuning nprobe for better recall if needed.")
        else:
            print("\n💡 RECOMMENDATION: Tune IVF parameters (n_clusters, nprobe)")
            print("   or use Flat index if accuracy is critical.")

        print(f"{'=' * 70}\n")

        # === ASSERTIONS ===
        # Verify IVF provides meaningful speedup
        assert search_speedup > 1.5, f"IVF should be faster than Flat, got {search_speedup:.2f}x"

        # Verify IVF maintains reasonable recall
        assert mean_recall > 70, f"IVF recall too low: {mean_recall:.1f}%"


@pytest.mark.stress
class TestIndexComparison1k:
    """Quick verification test with 1k vectors (runs in ~1 second).

    This serves as a smoke test to verify the comparison logic works
    before running the full 100k vector test.
    """

    N_VECTORS = 1_000
    DIMENSION = 128
    N_QUERIES = 10
    K = 10
    N_CLUSTERS = 32
    NPROBE = 8

    def test_quick_comparison(self) -> None:
        """Quick comparison test with 1k vectors."""
        print(f"\n{'=' * 70}")
        print(f"QUICK VERIFICATION: {self.N_VECTORS:,} vectors")
        print(f"{'=' * 70}\n")

        # Generate test data
        np.random.seed(42)
        vectors = np.random.randn(self.N_VECTORS, self.DIMENSION).astype(np.float32)
        vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
        chunk_ids = [ChunkId(f"chunk-{i}") for i in range(self.N_VECTORS)]
        query = vectors[0].tolist()  # Use first vector as query

        # Test Flat
        print("[1/2] Testing FlatIndex...")
        flat = FlatIndex(dimension=self.DIMENSION)
        for cid, vec in zip(chunk_ids, vectors):
            flat.insert(cid, vec.tolist())
        flat_results = flat.search(query, k=self.K)
        print(f"  ✓ FlatIndex: {len(flat_results)} results")

        # Test IVF
        print("[2/2] Testing IVFIndex...")
        ivf = IVFIndex(dimension=self.DIMENSION, n_clusters=self.N_CLUSTERS)
        ivf.train([(cid, vec.tolist()) for cid, vec in zip(chunk_ids, vectors)])
        ivf_results = ivf.search(query, k=self.K, nprobe=self.NPROBE)
        print(f"  ✓ IVFIndex: {len(ivf_results)} results")

        # Compare
        flat_ids = set(cid for cid, _ in flat_results)
        ivf_ids = set(cid for cid, _ in ivf_results)
        recall = len(flat_ids.intersection(ivf_ids)) / len(flat_ids) * 100

        print(f"\n✓ Quick test passed! Recall: {recall:.1f}%")
        print(f"{'=' * 70}\n")

        assert len(flat_results) > 0
        assert len(ivf_results) > 0
        assert recall >= 40  # Sanity check - IVF should find at least 40% of results


def test_marker_explanation() -> None:
    """Explain how to run stress tests.

    This test will always pass and serves as documentation.
    It's NOT marked as stress so it runs by default.
    """
    print("\n" + "=" * 70)
    print("PERFORMANCE TEST INFORMATION")
    print("=" * 70)
    print("\n📊 This directory contains performance comparison tests.")
    print("\n🏃 Quick tests:")
    print("  pytest tests/performance/test_index_comparison.py::test_marker_explanation")
    print("\n⚠️  Stress tests (marked with @pytest.mark.stress):")
    print("  • These are HEAVY tests (100k vectors)")
    print("  • Runtime: ~30-60 seconds")
    print("  • Not run by default to keep CI fast")
    print("\n🔧 To run ONLY stress tests:")
    print("  pytest -m stress tests/performance/ -v -s")
    print("\n🚫 To run tests and SKIP stress tests:")
    print("  pytest -m 'not stress' tests/")
    print("\n✅ To run quick verification (1k vectors):")
    print("  pytest -m stress tests/performance/ -k '1k' -v -s")
    print("\n📝 Recommendation for CI:")
    print("  Add '-m \"not stress\"' to your pytest command to skip heavy tests")
    print("=" * 70 + "\n")
