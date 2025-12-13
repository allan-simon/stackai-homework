# Performance Tests

This directory contains performance comparison tests for vector indexes.

## Overview

The tests compare **FlatIndex** (brute-force) vs **IVFIndex** (clustering-based) performance on various dataset sizes.

## Test Types

### 📊 Documentation Test (Always Runs)
- **Test**: `test_marker_explanation`
- **Runtime**: < 1 second
- **Purpose**: Prints usage instructions
- **Run**: `pytest tests/performance/test_index_comparison.py::test_marker_explanation -s`

### ⚡ Quick Verification Test (1k vectors)
- **Test**: `TestIndexComparison1k::test_quick_comparison`
- **Runtime**: ~1 second
- **Purpose**: Smoke test to verify comparison logic
- **Run**: `pytest -m stress tests/performance/ -k '1k' -v -s`

### 🔥 Full Stress Test (100k vectors)
- **Test**: `TestIndexComparison100k`
- **Runtime**: ~30-60 seconds
- **Purpose**: Comprehensive performance comparison
- **Run**: `pytest -m stress tests/performance/ -k '100k' -v -s`

## Usage

### Run Quick Verification Only
```bash
pytest -m stress tests/performance/ -k '1k' -v -s
```

### Run Full 100k Stress Test
```bash
pytest -m stress tests/performance/ -k '100k' -v -s
```

### Run ALL Stress Tests (1k + 100k)
```bash
pytest -m stress tests/performance/ -v -s
```

### Skip Stress Tests in CI
```bash
# Run all tests EXCEPT stress tests
pytest -m 'not stress' tests/
```

## Expected Results

The tests measure and compare:

1. **Build Time**: Time to insert all vectors
2. **Search Performance**:
   - Mean latency (ms)
   - p50, p95, p99 latencies
   - Throughput (queries/second)
3. **Recall**: Percentage of IVF results that match Flat's exact results
4. **Memory Usage**: Estimated memory consumption

### Typical Results (100k vectors, 128 dimensions)

| Metric | FlatIndex | IVFIndex (k=256, nprobe=16) | Speedup |
|--------|-----------|------------------------------|---------|
| Build Time | ~5-10s | ~5-10s | ~1x |
| Mean Search | ~50-100ms | ~5-10ms | **5-10x** |
| p95 Search | ~80-120ms | ~8-15ms | **5-10x** |
| Recall | 100% (exact) | 90-95% | - |
| Memory | ~50 MB | ~52 MB | +4% |

## Configuration

### IVF Parameters (in test)
- `N_CLUSTERS`: 256 (number of k-means clusters)
- `NPROBE`: 16 (number of clusters to search)
- Higher `nprobe` = better recall, slower search
- Higher `n_clusters` = faster search but higher build time

### Test Configuration
```python
# For 100k test
N_VECTORS = 100_000
DIMENSION = 128
N_QUERIES = 100
K = 10  # Number of results to retrieve
```

## Markers

Tests use pytest markers for organization:
- `@pytest.mark.stress`: Heavy computational tests (not run by default)

Register markers in `pyproject.toml`:
```toml
[tool.pytest.ini_options]
markers = [
    "stress: marks tests as stress tests (not run by default, use -m stress)",
]
```

## CI Integration

Add this to your CI pipeline to skip stress tests:
```yaml
# .github/workflows/ci.yml
- name: Run tests (skip stress tests)
  run: uv run pytest -m 'not stress' --cov --cov-report=xml
```

## Interpreting Results

### Good IVF Configuration
- ✅ Search speedup > 3x
- ✅ Recall > 90%
- ✅ Memory overhead < 10%

### Tune IVF Parameters If
- ⚠️ Speedup < 2x → Increase `n_clusters`
- ⚠️ Recall < 85% → Increase `nprobe`
- ⚠️ Build time too high → Decrease `n_clusters`

## Notes

- Tests use `np.random.seed(42)` for reproducibility
- Vectors are L2-normalized for cosine similarity
- FlatIndex provides 100% recall (exact search baseline)
- IVF provides approximate search with speed-accuracy tradeoff
