#!/usr/bin/env python3
"""Standalone benchmark runner for vector database indexes.

This script provides a user-friendly CLI for benchmarking vector indexes
without requiring pytest. Results can be exported to JSON or CSV for
documentation and analysis.

Usage:
    python benchmarks/run_benchmark.py --help
    python benchmarks/run_benchmark.py --vectors 10000 --dimension 128
    python benchmarks/run_benchmark.py --export-json results.json
    python benchmarks/run_benchmark.py --export-csv results.csv
    python benchmarks/run_benchmark.py --quick  # Run with 1k vectors for testing
"""

import argparse
import csv
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import numpy as np

from vectordb.domain.types import ChunkId
from vectordb.indexing import FlatIndex, HNSWIndex, IVFIndex


@dataclass
class BenchmarkConfig:
    """Configuration for benchmark run."""

    n_vectors: int = 100_000
    dimension: int = 128
    n_queries: int = 100
    k: int = 10

    # IVF parameters
    ivf_n_clusters: int = 256
    ivf_nprobe: int = 64  # Increased for better recall at scale

    # HNSW parameters
    hnsw_m: int = 16
    hnsw_ef_construction: int = 200
    hnsw_ef_search: int = 200  # Increased for better recall at scale


@dataclass
class IndexResult:
    """Results for a single index type."""

    index_type: str
    build_time_seconds: float
    mean_search_ms: float
    p50_search_ms: float
    p95_search_ms: float
    p99_search_ms: float
    throughput_qps: float
    memory_mb: float
    recall_mean: float | None = None
    recall_min: float | None = None
    recall_p5: float | None = None


@dataclass
class BenchmarkResults:
    """Complete benchmark results."""

    config: BenchmarkConfig
    flat: IndexResult
    ivf: IndexResult
    hnsw: IndexResult
    timestamp: str


class BenchmarkRunner:
    """Runner for vector index benchmarks."""

    def __init__(self, config: BenchmarkConfig):
        self.config = config
        self.vectors: np.ndarray | None = None
        self.queries: np.ndarray | None = None
        self.chunk_ids: list[ChunkId] | None = None

    def generate_data(self) -> None:
        """Generate test vectors and queries."""
        print(f"\n{'=' * 80}")
        print("GENERATING TEST DATA")
        print(f"{'=' * 80}")
        print(f"  Vectors: {self.config.n_vectors:,} x {self.config.dimension} dimensions")
        print(f"  Queries: {self.config.n_queries}")
        print(f"{'=' * 80}\n")

        # Generate random vectors
        np.random.seed(42)
        self.vectors = np.random.randn(self.config.n_vectors, self.config.dimension).astype(
            np.float32
        )

        # Normalize vectors
        norms = np.linalg.norm(self.vectors, axis=1, keepdims=True)
        self.vectors = self.vectors / norms

        # Generate queries
        self.queries = np.random.randn(self.config.n_queries, self.config.dimension).astype(
            np.float32
        )
        query_norms = np.linalg.norm(self.queries, axis=1, keepdims=True)
        self.queries = self.queries / query_norms

        # Generate chunk IDs
        self.chunk_ids = [ChunkId(f"chunk-{i}") for i in range(self.config.n_vectors)]

        print("✓ Data generation complete\n")

    def benchmark_flat(self) -> tuple[IndexResult, list[list[tuple[ChunkId, float]]]]:
        """Benchmark Flat index."""
        assert self.vectors is not None and self.queries is not None
        assert self.chunk_ids is not None

        print(f"{'=' * 80}")
        print("BENCHMARKING: FLAT INDEX (Exact Search)")
        print(f"{'=' * 80}\n")

        # Build
        print("[1/2] Building index...")
        index = FlatIndex(dimension=self.config.dimension)

        start = time.time()
        for chunk_id, vector in zip(self.chunk_ids, self.vectors):
            index.insert(chunk_id, vector.tolist())
        build_time = time.time() - start

        print(f"  ✓ Build time: {build_time:.2f}s")

        # Search
        print("[2/2] Running queries...")
        search_times = []
        all_results = []

        for query in self.queries:
            start = time.time()
            results = index.search(query.tolist(), k=self.config.k)
            search_times.append(time.time() - start)
            all_results.append(results)

        # Calculate metrics
        search_times_ms = np.array(search_times) * 1000
        mean = np.mean(search_times_ms)
        p50 = np.percentile(search_times_ms, 50)
        p95 = np.percentile(search_times_ms, 95)
        p99 = np.percentile(search_times_ms, 99)
        throughput = 1000 / mean

        # Memory estimation
        vector_memory = self.config.n_vectors * self.config.dimension * 4
        metadata_memory = self.config.n_vectors * 100
        memory_mb = (vector_memory + metadata_memory) / (1024 * 1024)

        print(f"  ✓ Mean latency: {mean:.2f}ms")
        print(f"  ✓ p95 latency:  {p95:.2f}ms")
        print(f"  ✓ Throughput:   {throughput:.0f} QPS")
        print(f"  ✓ Memory:       {memory_mb:.1f} MB")
        print()

        result = IndexResult(
            index_type="flat",
            build_time_seconds=build_time,
            mean_search_ms=mean,
            p50_search_ms=p50,
            p95_search_ms=p95,
            p99_search_ms=p99,
            throughput_qps=throughput,
            memory_mb=memory_mb,
            recall_mean=1.0,  # Flat is always 100% recall
            recall_min=1.0,
            recall_p5=1.0,
        )

        return result, all_results

    def benchmark_ivf(self, flat_results: list[list[tuple[ChunkId, float]]]) -> IndexResult:
        """Benchmark IVF index."""
        assert self.vectors is not None and self.queries is not None
        assert self.chunk_ids is not None

        print(f"{'=' * 80}")
        print("BENCHMARKING: IVF INDEX (Approximate Search)")
        print(f"{'=' * 80}")
        print(
            f"  Parameters: n_clusters={self.config.ivf_n_clusters}, "
            f"nprobe={self.config.ivf_nprobe}\n"
        )

        # Build
        print("[1/2] Building index...")
        index = IVFIndex(dimension=self.config.dimension, n_clusters=self.config.ivf_n_clusters)

        start = time.time()
        training_data = [(cid, vec.tolist()) for cid, vec in zip(self.chunk_ids, self.vectors)]
        index.train(training_data)
        build_time = time.time() - start

        print(f"  ✓ Build time: {build_time:.2f}s")

        # Search
        print("[2/2] Running queries...")
        search_times = []
        all_results = []

        for query in self.queries:
            start = time.time()
            results = index.search(query.tolist(), k=self.config.k, nprobe=self.config.ivf_nprobe)
            search_times.append(time.time() - start)
            all_results.append(results)

        # Calculate metrics
        search_times_ms = np.array(search_times) * 1000
        mean = np.mean(search_times_ms)
        p50 = np.percentile(search_times_ms, 50)
        p95 = np.percentile(search_times_ms, 95)
        p99 = np.percentile(search_times_ms, 99)
        throughput = 1000 / mean

        # Memory estimation
        vector_memory = self.config.n_vectors * self.config.dimension * 4
        centroid_memory = self.config.ivf_n_clusters * self.config.dimension * 4
        metadata_memory = self.config.n_vectors * 100
        memory_mb = (vector_memory + centroid_memory + metadata_memory) / (1024 * 1024)

        # Calculate recall
        recalls = []
        for flat_res, ivf_res in zip(flat_results, all_results):
            flat_ids = set(cid for cid, _ in flat_res)
            ivf_ids = set(cid for cid, _ in ivf_res)
            if len(flat_ids) > 0:
                recall = len(flat_ids.intersection(ivf_ids)) / len(flat_ids)
                recalls.append(recall)

        recall_mean = np.mean(recalls)
        recall_min = np.min(recalls)
        recall_p5 = np.percentile(recalls, 5)

        print(f"  ✓ Mean latency: {mean:.2f}ms")
        print(f"  ✓ p95 latency:  {p95:.2f}ms")
        print(f"  ✓ Throughput:   {throughput:.0f} QPS")
        print(f"  ✓ Recall:       {recall_mean * 100:.1f}%")
        print(f"  ✓ Memory:       {memory_mb:.1f} MB")
        print()

        return IndexResult(
            index_type="ivf",
            build_time_seconds=build_time,
            mean_search_ms=mean,
            p50_search_ms=p50,
            p95_search_ms=p95,
            p99_search_ms=p99,
            throughput_qps=throughput,
            memory_mb=memory_mb,
            recall_mean=recall_mean,
            recall_min=recall_min,
            recall_p5=recall_p5,
        )

    def benchmark_hnsw(self, flat_results: list[list[tuple[ChunkId, float]]]) -> IndexResult:
        """Benchmark HNSW index."""
        assert self.vectors is not None and self.queries is not None
        assert self.chunk_ids is not None

        print(f"{'=' * 80}")
        print("BENCHMARKING: HNSW INDEX (Graph-Based Search)")
        print(f"{'=' * 80}")
        print(
            f"  Parameters: M={self.config.hnsw_m}, "
            f"ef_construction={self.config.hnsw_ef_construction}, "
            f"ef_search={self.config.hnsw_ef_search}\n"
        )

        # Build
        print("[1/2] Building index...")
        index = HNSWIndex(
            dimension=self.config.dimension,
            M=self.config.hnsw_m,
            ef_construction=self.config.hnsw_ef_construction,
        )

        start = time.time()
        for chunk_id, vector in zip(self.chunk_ids, self.vectors):
            index.insert(chunk_id, vector.tolist())
        build_time = time.time() - start

        print(f"  ✓ Build time: {build_time:.2f}s")

        # Search
        print("[2/2] Running queries...")
        search_times = []
        all_results = []

        for query in self.queries:
            start = time.time()
            results = index.search(
                query.tolist(), k=self.config.k, ef_search=self.config.hnsw_ef_search
            )
            search_times.append(time.time() - start)
            all_results.append(results)

        # Calculate metrics
        search_times_ms = np.array(search_times) * 1000
        mean = np.mean(search_times_ms)
        p50 = np.percentile(search_times_ms, 50)
        p95 = np.percentile(search_times_ms, 95)
        p99 = np.percentile(search_times_ms, 99)
        throughput = 1000 / mean

        # Memory estimation
        vector_memory = self.config.n_vectors * self.config.dimension * 4
        avg_layers = 1 / np.log(2)
        graph_memory = self.config.n_vectors * self.config.hnsw_m * avg_layers * 8
        metadata_memory = self.config.n_vectors * 100
        memory_mb = (vector_memory + graph_memory + metadata_memory) / (1024 * 1024)

        # Calculate recall
        recalls = []
        for flat_res, hnsw_res in zip(flat_results, all_results):
            flat_ids = set(cid for cid, _ in flat_res)
            hnsw_ids = set(cid for cid, _ in hnsw_res)
            if len(flat_ids) > 0:
                recall = len(flat_ids.intersection(hnsw_ids)) / len(flat_ids)
                recalls.append(recall)

        recall_mean = np.mean(recalls)
        recall_min = np.min(recalls)
        recall_p5 = np.percentile(recalls, 5)

        print(f"  ✓ Mean latency: {mean:.2f}ms")
        print(f"  ✓ p95 latency:  {p95:.2f}ms")
        print(f"  ✓ Throughput:   {throughput:.0f} QPS")
        print(f"  ✓ Recall:       {recall_mean * 100:.1f}%")
        print(f"  ✓ Memory:       {memory_mb:.1f} MB")
        print()

        return IndexResult(
            index_type="hnsw",
            build_time_seconds=build_time,
            mean_search_ms=mean,
            p50_search_ms=p50,
            p95_search_ms=p95,
            p99_search_ms=p99,
            throughput_qps=throughput,
            memory_mb=memory_mb,
            recall_mean=recall_mean,
            recall_min=recall_min,
            recall_p5=recall_p5,
        )

    def run(self) -> BenchmarkResults:
        """Run complete benchmark suite."""
        print(f"\n{'=' * 80}")
        print("VECTOR INDEX BENCHMARK SUITE")
        print(f"{'=' * 80}")
        print("  Configuration:")
        print(f"    Vectors:    {self.config.n_vectors:,}")
        print(f"    Dimension:  {self.config.dimension}")
        print(f"    Queries:    {self.config.n_queries}")
        print(f"    k:          {self.config.k}")
        print(f"{'=' * 80}\n")

        # Generate data
        self.generate_data()

        # Run benchmarks
        flat_result, flat_results_list = self.benchmark_flat()
        ivf_result = self.benchmark_ivf(flat_results_list)
        hnsw_result = self.benchmark_hnsw(flat_results_list)

        # Print summary
        self._print_summary(flat_result, ivf_result, hnsw_result)

        # Create results object
        return BenchmarkResults(
            config=self.config,
            flat=flat_result,
            ivf=ivf_result,
            hnsw=hnsw_result,
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
        )

    def _print_summary(self, flat: IndexResult, ivf: IndexResult, hnsw: IndexResult) -> None:
        """Print comparison summary."""
        print(f"{'=' * 80}")
        print("SUMMARY")
        print(f"{'=' * 80}\n")

        print("Build Time:")
        print(f"  Flat:  {flat.build_time_seconds:>8.2f}s")
        print(f"  IVF:   {ivf.build_time_seconds:>8.2f}s")
        print(f"  HNSW:  {hnsw.build_time_seconds:>8.2f}s")

        print("\nSearch Performance (Mean Latency):")
        print(f"  Flat:  {flat.mean_search_ms:>8.2f}ms  (baseline)")
        print(
            f"  IVF:   {ivf.mean_search_ms:>8.2f}ms  "
            f"({flat.mean_search_ms / ivf.mean_search_ms:.1f}x faster)"
        )
        print(
            f"  HNSW:  {hnsw.mean_search_ms:>8.2f}ms  "
            f"({flat.mean_search_ms / hnsw.mean_search_ms:.1f}x faster)"
        )

        print("\nRecall:")
        print("  Flat:  100.0%  (exact)")
        print(f"  IVF:   {(ivf.recall_mean or 0) * 100:>5.1f}%")
        print(f"  HNSW:  {(hnsw.recall_mean or 0) * 100:>5.1f}%")

        print("\nMemory:")
        print(f"  Flat:  {flat.memory_mb:>8.1f} MB")
        print(f"  IVF:   {ivf.memory_mb:>8.1f} MB")
        print(f"  HNSW:  {hnsw.memory_mb:>8.1f} MB")

        # Recommendation
        print("\n" + "=" * 80)
        print("RECOMMENDATION")
        print("=" * 80)

        hnsw_speedup = flat.mean_search_ms / hnsw.mean_search_ms
        if hnsw_speedup > 10 and (hnsw.recall_mean or 0) > 0.95:
            print("🥇 HNSW is the clear winner for this dataset!")
            print(f"   {hnsw_speedup:.0f}x faster with {(hnsw.recall_mean or 0) * 100:.1f}% recall")
        elif hnsw_speedup > 5 and (hnsw.recall_mean or 0) > 0.90:
            print("👍 HNSW provides excellent performance for this dataset")
            print(f"   {hnsw_speedup:.0f}x speedup with minimal accuracy loss")
        else:
            print("💡 Consider tuning parameters or using Flat for exact results")

        print("=" * 80 + "\n")


def export_json(results: BenchmarkResults, filepath: Path) -> None:
    """Export results to JSON file."""
    data = {
        "config": asdict(results.config),
        "flat": asdict(results.flat),
        "ivf": asdict(results.ivf),
        "hnsw": asdict(results.hnsw),
        "timestamp": results.timestamp,
    }

    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)

    print(f"✓ Results exported to {filepath}")


def export_csv(results: BenchmarkResults, filepath: Path) -> None:
    """Export results to CSV file."""
    with open(filepath, "w", newline="") as f:
        writer = csv.writer(f)

        # Header
        writer.writerow(
            [
                "Index Type",
                "Build Time (s)",
                "Mean Latency (ms)",
                "p50 Latency (ms)",
                "p95 Latency (ms)",
                "p99 Latency (ms)",
                "Throughput (QPS)",
                "Memory (MB)",
                "Recall Mean",
                "Recall Min",
            ]
        )

        # Data rows
        for result in [results.flat, results.ivf, results.hnsw]:
            writer.writerow(
                [
                    result.index_type,
                    f"{result.build_time_seconds:.2f}",
                    f"{result.mean_search_ms:.2f}",
                    f"{result.p50_search_ms:.2f}",
                    f"{result.p95_search_ms:.2f}",
                    f"{result.p99_search_ms:.2f}",
                    f"{result.throughput_qps:.0f}",
                    f"{result.memory_mb:.1f}",
                    f"{(result.recall_mean or 0) * 100:.1f}%",
                    f"{(result.recall_min or 0) * 100:.1f}%",
                ]
            )

    print(f"✓ Results exported to {filepath}")


def main() -> None:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Benchmark vector database indexes",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Quick test with 1k vectors
  python benchmarks/run_benchmark.py --quick

  # Full benchmark with 100k vectors (default)
  python benchmarks/run_benchmark.py

  # Custom configuration
  python benchmarks/run_benchmark.py --vectors 50000 --dimension 256

  # Export results
  python benchmarks/run_benchmark.py --export-json results.json
  python benchmarks/run_benchmark.py --export-csv results.csv
  python benchmarks/run_benchmark.py --export-json r.json --export-csv r.csv
        """,
    )

    parser.add_argument(
        "--vectors",
        type=int,
        default=100_000,
        help="Number of vectors to index (default: 100,000)",
    )
    parser.add_argument(
        "--dimension", type=int, default=128, help="Vector dimension (default: 128)"
    )
    parser.add_argument(
        "--queries",
        type=int,
        default=100,
        help="Number of test queries (default: 100)",
    )
    parser.add_argument(
        "--k", type=int, default=10, help="Number of nearest neighbors (default: 10)"
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Quick test with 1,000 vectors",
    )
    parser.add_argument(
        "--export-json",
        type=Path,
        metavar="FILE",
        help="Export results to JSON file",
    )
    parser.add_argument(
        "--export-csv",
        type=Path,
        metavar="FILE",
        help="Export results to CSV file",
    )

    args = parser.parse_args()

    # Create config
    config = BenchmarkConfig(
        n_vectors=1_000 if args.quick else args.vectors,
        dimension=args.dimension,
        n_queries=args.queries,
        k=args.k,
    )

    # Run benchmark
    runner = BenchmarkRunner(config)
    results = runner.run()

    # Export if requested
    if args.export_json:
        export_json(results, args.export_json)

    if args.export_csv:
        export_csv(results, args.export_csv)


if __name__ == "__main__":
    main()
