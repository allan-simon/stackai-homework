# Index Persistence & Recovery

Rebuild-on-startup strategy for vector indexes.

---

## Approach

**Storage:**
- Vectors: SQLite `chunks` table (source of truth)
- Index structures: **Not persisted** (rebuilt on startup)

**Recovery:**
1. App starts → indexes empty
2. Read all chunks from SQLite
3. Rebuild indexes by inserting each vector
4. Mark ready → accept traffic

---

## Trade-offs

| | Rebuild-on-Startup | Sync Snapshots | Async Snapshots |
|---|---|---|---|
| **Write performance** | Excellent (no serialization) | Poor (blocking) | Good (background) |
| **Recovery time** | O(n) ~0.3ms/vector | Fast (deserialize) | Fast |
| **Complexity** | Low | Medium | High |
| **Consistency** | Always (rebuilt from truth) | Risk of stale | Risk of lag |

**Our choice:** Rebuild-on-startup
- Zero write overhead (critical for production)
- Simple implementation
- Acceptable startup time at current scale (<100k vectors = ~30s)

**Future:** Add async snapshots if recovery time becomes an issue (>1M vectors).

---

## Health Checks

### `/health` (Liveness)
- Returns 200 if process alive
- Kubernetes uses this to detect crashes

### `/ready` (Readiness)
- Returns 503 during recovery (warm-up)
- Returns 200 when indexes loaded
- Kubernetes waits before routing traffic

### Recovery Timeline (100k vectors)
```
t=0s:    Container starts
t=2s:    Recovery begins
t=32s:   Recovery complete (100k vectors @ 0.3ms each)
t=32s:   /ready returns 200
t=33s:   K8s routes traffic
```

---

## Kubernetes Config

```yaml
readinessProbe:
  httpGet:
    path: /ready
    port: 8000
  initialDelaySeconds: 5
  periodSeconds: 5
  failureThreshold: 60  # Allow up to 5 min recovery

livenessProbe:
  httpGet:
    path: /health
    port: 8000
  initialDelaySeconds: 10
  periodSeconds: 10
```

---

## Implementation

**IndexRecoveryService** (`src/vectordb/services/index_recovery.py`)
- Lists all libraries from SQLite
- Fetches all chunks per library
- Rebuilds indexes via `index.insert(vector)`

**IndexManager warm-up state:**
- Starts with `_is_warming_up = True`
- Recovery marks ready via `mark_ready()`
- `/ready` endpoint checks this

**Startup sequence** (`main.py` lifespan):
```python
1. Initialize database
2. Create repositories
3. Create IndexManager (warm-up state)
4. Run IndexRecoveryService
5. Mark IndexManager ready
6. Accept requests
```

---

## Testing

`tests/integration/test_index_persistence.py`:
- Recovery recovers all libraries and vectors
- Search works after recovery
- Warm-up state tracking
- End-to-end restart simulation

---

## Production Considerations

### Monitoring
- Recovery duration (logged at startup)
- Vectors recovered per library
- Readiness probe failures (slow recovery indicator)

### Scalability Guidelines
| Vectors | Recovery Time | Recommendation |
|---------|---------------|----------------|
| <100k | <30s | No action needed |
| 100k-1M | 30s-5min | Monitor, plan snapshots |
| >1M | >5min | Implement async snapshots |

### High Availability
- Other replicas serve traffic during recovery
- Rolling updates = zero downtime
- Readiness probe prevents routing to warming pods

---

## Future Enhancement: Async Snapshots

**Strategy:**
- Snapshot every N operations or T seconds
- Background thread serializes to SQLite
- Recovery: deserialize snapshot + replay since snapshot

**Benefits:**
- Fast recovery (deserialize vs rebuild)
- No write blocking (async)
- Configurable tradeoffs

**Implementation:**
- Use existing `get_state()` / `from_state()` methods
- SQLite `index_snapshots` table
- Pickle for serialization
