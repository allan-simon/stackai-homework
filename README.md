# Vector Database - REST API

A Vector Database with REST API implementing distributed consensus, multiple indexing algorithms, and durable execution.

---

## What's Here

**Core:**
- CRUD operations for libraries, documents, and chunks
- Three vector indexing algorithms (Flat, IVF, HNSW) - implemented from scratch, no FAISS/Pinecone
- k-NN search with metadata filtering
- Thread-safe concurrent operations (reader-writer locks)
- FastAPI + Pydantic for type-safe endpoints
- Docker containerization

**Extra:**
- Full Raft consensus implementation (3-node cluster with leader election, log replication)
- Persistence (SQLite with rebuild-on-startup strategy)
- Python SDK client (async, fully typed)
- Temporal workflows for durable RAG pipelines

---

## Quick Start

```bash
# Single node
docker-compose up --build
# API at http://localhost:8000/docs

# Full cluster (3 nodes + frontend + Temporal)
docker-compose -f docker/docker-compose.full-demo.yml up --build
# Frontend: http://localhost:3000
# Temporal UI: http://localhost:8080
```

Example usage:
```bash
curl -X POST http://localhost:8000/libraries \
  -H "Content-Type: application/json" \
  -d '{"name": "docs", "vector_dimension": 768, "index_type": "hnsw"}'

curl -X POST http://localhost:8000/libraries/{id}/search \
  -d '{"query_vector": [...], "k": 10, "filters": {"source": {"eq": "docs"}}}'
```

---

## Architecture

```mermaid
graph TB
    subgraph "Client Layer"
        UI[Frontend :3000]
        SDK[Python SDK]
    end

    subgraph "Raft Cluster"
        N1[Node 1 LEADER :8001]
        N2[Node 2 FOLLOWER :8002]
        N3[Node 3 FOLLOWER :8003]
        N1 -->|Replication| N2
        N1 -->|Replication| N3
    end

    subgraph "Storage"
        DB1[(SQLite Node 1)]
        DB2[(SQLite Node 2)]
        DB3[(SQLite Node 3)]
    end

    UI --> N1
    SDK --> N1
    N1 --> DB1
    N2 --> DB2
    N3 --> DB3

    style N1 fill:#90EE90
    style N2 fill:#87CEEB
    style N3 fill:#87CEEB
```

**Stack:** Python 3.14, FastAPI, SQLite, asyncio throughout

---

## Technical Decisions

### Indexing Algorithms

Three algorithms built from scratch:

| Algorithm | Complexity | Best For | Recall |
|-----------|-----------|----------|--------|
| Flat | O(n·d) | <10k vectors | 100% |
| IVF | O(d·k + m·d) | 10k-1M vectors | ~94% |
| HNSW | O(log n·ef·d) | >100k vectors | ~97% |

**Flat** is brute-force baseline. **IVF** uses k-means clustering to partition space. **HNSW** builds a multi-layer graph for approximate search.

<details>
<summary>Implementation details</summary>

- **Flat** (`src/vectordb/indexing/flat_index.py`): Vectorized numpy operations, perfect recall
- **IVF** (`src/vectordb/indexing/ivf_index.py`): k-means training, inverted lists per cluster
- **HNSW** (`src/vectordb/indexing/hnsw_index.py`): Skip-list inspired layers, greedy beam search

All use cosine similarity with normalized vectors.

Benchmarks: [`benchmarks/README.md`](benchmarks/README.md)

</details>

### Distributed Consensus

Full Raft implementation for strong consistency:

```mermaid
sequenceDiagram
    Client->>Leader: Write request
    Leader->>Leader: Append to log
    Leader->>Follower1: AppendEntries
    Leader->>Follower2: AppendEntries
    Follower1-->>Leader: ACK
    Follower2-->>Leader: ACK
    Note over Leader: Majority (2/3) ACK
    Leader->>Leader: Commit, apply to SQLite
    Leader-->>Client: Success
```

**Implemented:**
- Leader election (randomized timeouts prevent split votes)
- Log replication (majority quorum)
- Strong consistency (linearizable writes)
- Automatic failover (<1 second)

**Not implemented:**
- Linearizable reads (adds latency)
- Log compaction (not needed at current scale)
- Dynamic membership

Write coordinator abstracts Raft from application code. Details: [`LEADER_FOLLOWER.md`](LEADER_FOLLOWER.md)

### Persistence

Rebuild-on-startup strategy:
- Vectors stored in SQLite (source of truth)
- Indexes rebuilt from database on startup
- `/ready` endpoint blocks traffic during recovery

Trade-off: Zero write overhead vs proportional startup time (~0.3ms/vector). For 100k vectors, recovery takes ~30 seconds.

Details: [`docs/INDEX_PERSISTENCE.md`](docs/INDEX_PERSISTENCE.md)

### Concurrency

Reader-writer locks with asyncio:
```python
async with index.read():    # Multiple concurrent readers
    results = await index.search(query)

async with index.write():   # Exclusive writer
    await index.insert(vector)
```

Async chosen over threading for simpler reasoning, no GIL issues, natural fit with FastAPI.

---

## Testing

```bash
pytest tests/ -v                    # All tests
pytest --cov=vectordb tests/        # With coverage (87%)
```

- **Unit tests** (~150): Index algorithms, domain models, services
- **Integration tests** (~50): API flows, Raft replication, Temporal workflows
- **Chaos tests** (33): Leader crashes, network partitions, concurrent writes

Testing approach: behavior over mocks. Use in-memory repositories, test invariants (no data loss, no split brain).

Chaos methodology: [`CHAOS_TESTS_EFFECTIVENESS.md`](CHAOS_TESTS_EFFECTIVENESS.md)

---

## Design

Domain-Driven Design with layered architecture:
```
API (FastAPI) → Services → Repositories → Domain Models
```

SOLID principles: single responsibility per service, interfaces for indexes/repositories, dependency inversion throughout.

---

## Documentation

| File | Content |
|------|---------|
| [`README.md`](README.md) | This file |
| [`LEADER_FOLLOWER.md`](LEADER_FOLLOWER.md) | Raft implementation deep-dive |
| [`docs/INDEX_PERSISTENCE.md`](docs/INDEX_PERSISTENCE.md) | Persistence strategy |
| [`docker/DEMO-GUIDE.md`](docker/DEMO-GUIDE.md) | Demo walkthrough |
| [`src/vectordb_sdk/README.md`](src/vectordb_sdk/README.md) | SDK documentation |

---

## Project Structure

```
src/vectordb/
├── api/                 # FastAPI endpoints
├── domain/              # Domain models
├── services/            # Business logic
├── repositories/        # Data access
├── indexing/            # Flat, IVF, HNSW
├── clustering/          # Raft implementation
├── concurrency/         # RW locks
└── temporal_workflows/  # Durable workflows

tests/
├── unit/
├── integration/
└── chaos/
```

---

## Production Notes

What would change:
- Replace custom Raft with etcd/Consul (custom consensus is risky)
- Add async periodic snapshots for faster recovery at scale
- Prometheus metrics + Grafana dashboards
- Authentication (JWT) + TLS for Raft RPC
- For >10M vectors, consider Milvus/Weaviate (GPU acceleration)

---

## Dependencies

Core: FastAPI, Pydantic, numpy, sqlite3
Distributed: httpx, temporalio
Dev: pytest, mypy, ruff

See [`pyproject.toml`](pyproject.toml) for full list.

---

## Summary

- All core requirements + all 5 extra credit features
- 87% test coverage, 230+ tests including chaos engineering
- Custom Raft implementation (educational - demonstrates distributed systems understanding)
- Three indexing algorithms from scratch
- Clean architecture (DDD, SOLID principles, type hints throughout)

Time: ~4 days

Papers referenced: Raft (Ongaro 2014), HNSW (Malkov 2018), IVF (Jégou 2011)
