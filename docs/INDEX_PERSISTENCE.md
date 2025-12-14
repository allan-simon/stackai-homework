# Index Persistence & Recovery

## Overview

The Vector Database implements a **rebuild-on-startup** persistence strategy for vector indexes. This ensures data survives container restarts while maintaining optimal write performance.

## Architecture

### Persistence Strategy

**Data Storage:**
- **Vectors**: Persisted in SQLite `chunks` table (source of truth)
- **Index Structures**: **Not** persisted (rebuilt on startup)

**Recovery Process:**
1. Application starts → Indexes are empty
2. Recovery service reads all chunks from SQLite
3. Rebuilds in-memory indexes by inserting each vector
4. System marked as ready → Traffic accepted

### Why This Approach?

**Pros:**
- ✅ **Zero write overhead** - No serialization on every insert
- ✅ **Always consistent** - Rebuilt from source of truth
- ✅ **Simple implementation** - No complex snapshot logic
- ✅ **No data duplication** - Vectors stored once

**Cons:**
- ⚠️ **Startup time** - Proportional to data size (~0.3ms per vector)
  - 10k vectors: ~3 seconds
  - 100k vectors: ~30 seconds
  - 1M vectors: ~5 minutes

**Trade-off Rationale:**
- For this project scale, rebuild time is acceptable
- Write performance is critical for production workloads
- Can add periodic snapshots later as optimization (PR #2)

## Kubernetes Integration

### Health Check Endpoints

**Liveness Probe:** `GET /health`
- Returns 200 if process is alive
- Does not check index readiness

**Readiness Probe:** `GET /ready`
- Returns 503 during warm-up (index recovery)
- Returns 200 when indexes are loaded and system is ready
- Kubernetes waits for this before routing traffic

### Example Kubernetes Configuration

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: vectordb
spec:
  replicas: 3
  template:
    spec:
      containers:
      - name: vectordb
        image: vectordb:latest
        ports:
        - containerPort: 8000

        livenessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 10
          periodSeconds: 10

        readinessProbe:
          httpGet:
            path: /ready
            port: 8000
          initialDelaySeconds: 5
          periodSeconds: 5
          failureThreshold: 60  # Allow up to 5 minutes for recovery
```

## Recovery Timeline Example

```
t=0s:    Container starts
t=1s:    Database initialized
t=2s:    Recovery begins: "Loading 100,000 vectors from SQLite..."
t=32s:   Recovery complete: "Loaded 100,000 vectors in 30.2s"
t=32s:   System ready: Readiness probe returns 200
t=33s:   Kubernetes routes traffic to pod
```

## Implementation Details

### IndexRecoveryService

Located in `src/vectordb/services/index_recovery.py`

**Responsibilities:**
- List all libraries from SQLite
- For each library, fetch all chunks (via documents join)
- Rebuild index by calling `index.insert()` for each vector
- Track progress and statistics

**Key Methods:**
- `recover_all_indexes()` - Main recovery entry point
- `get_recovery_progress()` - Progress tracking for observability
- `is_ready()` - Check if recovery is complete

### IndexManager Warm-Up State

The `IndexManager` tracks warm-up state:
- Starts with `_is_warming_up = True`
- Recovery service marks it ready via `mark_ready()`
- `/ready` endpoint checks this state

### Startup Sequence

In `main.py` lifespan:
1. Initialize database
2. Create repositories
3. Create IndexManager (in warm-up state)
4. Run IndexRecoveryService
5. Mark IndexManager as ready
6. Start accepting requests

## Testing

### Integration Tests

Located in `tests/integration/test_index_persistence.py`

**Test Cases:**
- ✅ Recovery recovers all libraries and vectors
- ✅ Search works after recovery
- ✅ Empty database recovery
- ✅ Multiple libraries recovery
- ✅ Warm-up state tracking
- ✅ Progress tracking
- ✅ End-to-end restart simulation

**Run Tests:**
```bash
pytest tests/integration/test_index_persistence.py -v
```

## Future Enhancements (PR #2)

### Async Periodic Snapshots

Planned optimization to reduce recovery time:

**Strategy:**
- Snapshot every N operations (e.g., 1000 inserts) or T seconds (e.g., 5 minutes)
- Background thread serializes index state to SQLite
- On recovery: Deserialize snapshot + replay operations since snapshot

**Benefits:**
- Faster recovery (deserialize vs rebuild)
- Still no write blocking (async snapshots)
- Configurable trade-offs

**Implementation:**
- Use existing `get_state()` / `from_state()` methods
- SQLite `index_snapshots` table with BLOB column
- Pickle for serialization

## Production Considerations

### Monitoring

**Key Metrics:**
- Recovery duration (logged at startup)
- Number of vectors recovered per library
- Readiness probe failures (indicates slow recovery)

**Example Logs:**
```json
{"timestamp": "2025-12-14T15:30:00", "level": "INFO", "message": "Starting index recovery from SQLite"}
{"timestamp": "2025-12-14T15:30:32", "level": "INFO", "message": "Index recovery complete: 2 libraries, 100000 vectors in 32.5s"}
{"timestamp": "2025-12-14T15:30:32", "level": "INFO", "message": "System ready to serve traffic"}
```

### Scalability

**Recovery Time Formula:**
```
recovery_time = num_vectors × 0.3ms + overhead
```

**Guidelines:**
- < 100k vectors: Negligible impact (< 30s)
- 100k - 1M vectors: Acceptable (30s - 5 minutes)
- > 1M vectors: Consider snapshots (PR #2)

### High Availability

In a multi-replica deployment:
- Other replicas continue serving traffic during recovery
- Rolling updates ensure zero downtime
- Readiness probe prevents routing to warming pods

## Comparison with Alternatives

| Approach | Write Perf | Recovery Time | Complexity | Disk Usage |
|----------|------------|---------------|------------|------------|
| **Rebuild (Current)** | ✅ Best | ⚠️ O(n) | ✅ Low | ✅ Minimal |
| Sync Snapshots | ❌ Poor | ✅ Fast | ⚠️ Medium | ⚠️ High |
| Async Snapshots (Future) | ✅ Good | ✅ Fast | ⚠️ High | ⚠️ Medium |
| No Persistence | ✅ Best | ❌ N/A | ✅ Low | ✅ Minimal |

## References

- **HOMEWORK.md**: Extra Points #2 - Persistence to Disk
- **PLAN.md**: Phase 8 - Concurrency & Thread Safety + Persistence
- Source: `src/vectordb/services/index_recovery.py`
- Tests: `tests/integration/test_index_persistence.py`
