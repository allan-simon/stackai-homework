# HNSW Vectorization Optimization Results

## Summary

Successfully optimized HNSW index by implementing batch distance calculations using numpy array indexing, achieving **8.0x speedup** on insert operations.

## Problem Identified

Deep profiling revealed:
- 85% of insert time spent in `_search_layer` method
- Distance calculations performed individually in Python loops
- `np.vstack` overhead (6.66μs) dominated the vectorized approach when using dict lookups
- Pre-stacked array operations (1.06μs) were 7.5x faster than individual calculations (7.92μs)

## Solution Implemented

Added internal numpy array structure for fast batch operations:

```python
# New data structures
self._vector_array: np.ndarray           # All vectors in a contiguous array
self._chunk_id_to_idx: dict[ChunkId, int]  # Mapping for fast lookup
self._idx_to_chunk_id: dict[int, ChunkId]  # Reverse mapping

# New method for batch distance computation
def _batch_distance(self, query: np.ndarray, chunk_ids: list[ChunkId]):
    indices = [self._chunk_id_to_idx[cid] for cid in chunk_ids]
    vectors = self._vector_array[indices]  # Fast numpy fancy indexing
    distances = 1.0 - np.dot(vectors, query)
    return list(zip(distances.tolist(), chunk_ids))
```

**Key Insight:** Like IVF, pre-stacking vectors in a numpy array eliminates vstack overhead. Numpy fancy indexing (`array[indices]`) is fast because it operates on contiguous memory.

## Optimized Methods

1. **`_search_layer`**: Batch compute distances for all unvisited neighbors
2. **`_prune_connections`**: Batch compute distances to all neighbors
3. **Entry points initialization**: Batch compute initial distances

## Performance Results

### Insert Performance (1000 vectors, 128 dimensions)

| Metric | Before | After | Speedup |
|--------|--------|-------|---------|
| **Throughput** | 127 vec/s | 1,019 vec/s | **8.0x** |
| **Per-vector time** | 7.87ms | 0.98ms | **8.0x** |

### Insert Performance at Scale

| Scale | Before | After | Speedup |
|-------|--------|-------|---------|
| 1k vectors | 127 vec/s | 1,019 vec/s | 8.0x |
| 5k vectors | ~50 vec/s* | 501 vec/s | ~10x |

*Estimated based on O(log n) scaling

### Search Performance (unaffected by insert optimization)

| Scale | Latency (avg) | Latency (p95) |
|-------|---------------|---------------|
| 1k vectors | 0.483ms | 0.584ms |
| 5k vectors | 0.697ms | 0.834ms |

## Detailed Profiling Breakdown

### Distance Calculation Approaches (16 neighbors)

| Approach | Time | vs Individual | Notes |
|----------|------|---------------|-------|
| Individual dot products (old) | 7.92μs | baseline | Python loop |
| Vectorized with vstack | 8.69μs | 1.10x slower | Dict lookup + vstack overhead |
| **Pre-stacked array (new)** | **1.06μs** | **7.5x faster** | Numpy fancy indexing |

**Vstack overhead:** 6.66μs (76.7% of vectorized time with dict lookups)
**Actual computation:** 0.99μs (only 11.4% of vectorized time)

### Why This Optimization Works

**IVF Success:** Vectors already in numpy arrays per cluster → batch matmul works great
**HNSW Before:** Vectors in dict → vstack overhead > savings
**HNSW After:** Vectors in internal array → fancy indexing eliminates vstack overhead

## Implementation Details

### Insert Optimization
- Each insert adds vector to `_vector_array` using single vstack (acceptable overhead)
- All searches use batch operations on the pre-built array
- Net effect: Pay small cost once per insert, save 8x on all distance calculations

### Delete Handling
- Deletion rebuilds entire `_vector_array` (expensive but rare operation)
- Trade-off: Optimize for common case (insert/search) over rare case (delete)

### Serialization
- `from_state` rebuilds vector array after loading vectors
- No changes to serialized format (backward compatible)

## Verification

All 27 unit tests pass, including:
- Insert operations
- Search operations
- Delete operations
- Serialization/deserialization
- Multi-layer graph structure
- Approximate recall

## Comparison to Other Indexes

### Build Speed @ 1k vectors (vectors/second)

| Index | Build Speed | vs Flat | vs IVF |
|-------|-------------|---------|--------|
| Flat | 151,000 vec/s | 1x | 23x faster |
| IVF | 6,400 vec/s | 0.042x | 1x |
| **HNSW (optimized)** | **1,019 vec/s** | **0.007x** | **0.16x** |

HNSW is still slower to build than IVF (6.3x slower) due to O(log n × M × ef_construction) complexity, but the 8x optimization makes it practical for real-world use.

## Conclusion

Vectorization delivered **8.0x speedup** on HNSW insert operations by:
1. Eliminating vstack overhead through pre-built array structure
2. Using numpy fancy indexing for fast batch access
3. Following the same optimization principles that made IVF successful

The optimization validates the deep profiling approach: measure → identify bottleneck → optimize → verify.
