# Benchmarks

Comprehensive benchmark suite for comparing vector database indexing algorithms.

## Overview

This directory contains benchmarks for evaluating different aspects of the vector database:

1. **Index Comparison** (`compare_all_indexes.py`) - Compare Flat, IVF, and HNSW indexes
2. **Standalone Runner** (`run_benchmark.py`) - CLI tool for running benchmarks without pytest
3. **Concurrency Benchmarks** (`test_concurrency.py`) - Test concurrent read/write performance
4. **Scalability Analysis** (coming soon) - Test performance across dataset sizes

## Quick Start

### Run All Benchmarks

```bash
pytest -m benchmark benchmarks/ -v -s
```

### Run Specific Benchmark

```bash
# Compare all three indexes (Flat vs IVF vs HNSW)
pytest benchmarks/compare_all_indexes.py -v -s
```

## Benchmark 1: Index Comparison

Compares all three indexing algorithms on 100k vectors (128 dimensions):

- **Flat Index**: Exact brute-force search (baseline)
- **IVF Index**: Inverted File with k-means clustering
- **HNSW Index**: Hierarchical Navigable Small World graph

### Metrics Measured

- **Build Time**: Time to index 100k vectors
- **Search Latency**: Mean, p50, p95, p99 for 100 queries
- **Throughput**: Queries per second
- **Recall**: Accuracy compared to exact search
- **Memory Usage**: Estimated memory consumption

### Expected Results

On typical hardware (2023+):

| Index | Build Time | Search (p95) | Recall | Speedup vs Flat |
|-------|-----------|--------------|--------|-----------------|
| Flat  | ~2-3s     | ~80-100ms    | 100%   | 1x (baseline)   |
| IVF   | ~5-8s     | ~5-10ms      | 92-95% | 8-15x faster    |
| HNSW  | ~15-25s   | ~2-5ms       | 95-98% | 20-40x faster   |

## Configuration

### Test Parameters

```python
N_VECTORS = 100_000      # Number of vectors to index
DIMENSION = 128          # Vector dimensionality
N_QUERIES = 100          # Number of test queries
K = 10                   # Number of nearest neighbors

# IVF Configuration
IVF_N_CLUSTERS = 256     # Number of clusters
IVF_NPROBE = 64          # Clusters to search (higher = better recall)

# HNSW Configuration
HNSW_M = 16              # Connections per layer
HNSW_EF_CONSTRUCTION = 200
HNSW_EF_SEARCH = 200     # Search quality (higher = better recall)
```

### Customizing Parameters

Edit the class constants in `compare_all_indexes.py`:

```python
class TestAllIndexesComparison:
    N_VECTORS = 100_000  # Change this to test different sizes
    HNSW_EF_SEARCH = 50  # Tune for accuracy/speed trade-off
```

## CI Integration

Benchmarks are marked with `@pytest.mark.benchmark` and excluded from default CI runs to keep CI fast.

### Skip Benchmarks in CI

```bash
pytest -m "not benchmark" tests/
```

### Run Only Benchmarks

```bash
pytest -m benchmark benchmarks/
```

## Understanding the Results

### Build Time Trade-offs

- **Flat**: Fastest to build (no training), just inserts vectors
- **IVF**: Moderate build time (needs k-means clustering)
- **HNSW**: Slowest to build (constructs multi-layer graph)

### Search Performance

- **Flat**: O(n·d) - Linear scan, slow but exact
- **IVF**: O(d·k + m·d·k_neighbors) - Much faster, ~92-95% recall
- **HNSW**: O(log(n)·d·ef) - Fastest, ~95-98% recall

### Memory Overhead

- **Flat**: Baseline (just stores vectors)
- **IVF**: +1-2% (stores centroids)
- **HNSW**: +10-20% (stores graph connections)

### When to Use Each Index

| Use Case | Best Index | Reason |
|----------|-----------|---------|
| Small dataset (<10k) | Flat | Fast enough, exact results |
| Medium dataset (10k-100k) | IVF | Good balance of speed/accuracy |
| Large dataset (>100k) | HNSW | Best performance at scale |
| Need 100% accuracy | Flat | Exact search guaranteed |
| Real-time search | HNSW | Lowest latency |

## Troubleshooting

### Test Timeout

If benchmarks time out, reduce the dataset size:

```python
N_VECTORS = 10_000  # Instead of 100_000
```

### Low Recall

If approximate indexes have low recall (<90%):

- **IVF**: Increase `IVF_NPROBE` (searches more clusters)
  - nprobe=16: ~30-40% recall (too low!)
  - nprobe=32: ~50-60% recall (low)
  - nprobe=64: ~70-85% recall (good)
  - nprobe=128: ~90-95% recall (excellent, but slower)

- **HNSW**: Increase `HNSW_EF_SEARCH` (expands search candidate list)
  - ef_search=50: ~60-70% recall (too low!)
  - ef_search=100: ~80-85% recall (acceptable)
  - ef_search=200: ~95-98% recall (excellent)
  - ef_search=500: ~99% recall (near-perfect, but slower)

**Note**: These are approximate values for 100k vectors. The actual recall depends on data distribution and dimensionality.

### Out of Memory

If benchmarks crash due to memory:

- Reduce `N_VECTORS`
- Reduce `DIMENSION`
- Or run on a machine with more RAM

## Next Steps

After running the benchmarks:

1. Review the comprehensive comparison output
2. Choose the best index for your use case
3. Tune parameters for your specific dataset
4. Run your own tests with real data

## Benchmark 2: Standalone Runner

Run benchmarks without pytest, with export options:

```bash
# Quick test with 1k vectors
python benchmarks/run_benchmark.py --quick

# Full benchmark (100k vectors)
python benchmarks/run_benchmark.py

# Export results
python benchmarks/run_benchmark.py --export-json results.json --export-csv results.csv

# Custom configuration
python benchmarks/run_benchmark.py --vectors 50000 --dimension 256
```

## Benchmark 3: Concurrency Tests

Test multi-threaded performance and thread-safety:

```bash
# Run all concurrency tests
pytest benchmarks/test_concurrency.py -v -s -m benchmark

# Run only read concurrency tests
pytest benchmarks/test_concurrency.py::TestConcurrentReads -v -s -m benchmark

# Run only write concurrency tests
pytest benchmarks/test_concurrency.py::TestConcurrentWrites -v -s -m benchmark
```

### What's Tested

**Concurrent Reads:**
- Tests 1, 2, 4, 8, 16 threads performing searches simultaneously
- Measures throughput (QPS) and latency with different thread counts
- Calculates speedup and efficiency metrics
- Expected: Near-linear scaling for read-only workloads

**Concurrent Writes:**
- Tests 1, 2, 4, 8 threads inserting vectors simultaneously
- Reveals thread-safety issues and lock contention
- **Note**: HNSW uses locks for write safety (may limit scalability)

## Roadmap

- [x] Add standalone CLI benchmark runner
- [x] Add concurrency benchmarks (multiple threads)
- [x] Add export to JSON/CSV
- [ ] Add scalability analysis (1k to 1M vectors)
- [ ] Add visualization (graphs, charts)
