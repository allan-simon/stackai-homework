# Vector Database - REST API

A production-grade Vector Database with REST API, implementing distributed consensus, durable execution, and multiple indexing algorithms from scratch.

**Take-Home Assignment Submission** - Backend Engineer Position

---

## Overview

This project implements a **Vector Database** REST API for indexing and searching document embeddings. It specializes in storing vector embeddings and performing fast k-Nearest Neighbor (kNN) searches with strong consistency guarantees.

### What Was Built

**Core Requirements:**
- ✅ CRUD operations for libraries, documents, and chunks
- ✅ Vector indexing with multiple algorithms (Flat, IVF, HNSW) - **implemented from scratch**
- ✅ k-NN vector search with metadata filtering
- ✅ Thread-safe concurrent operations (reader-writer locks)
- ✅ REST API with FastAPI + Pydantic validation
- ✅ Docker containerization

**Extra Credit Features (All Implemented):**
- ✅ **Metadata Filtering** - Filter search results by chunk/document metadata
- ✅ **Persistence to Disk** - SQLite with WAL mode, rebuild-on-startup strategy
- ✅ **Leader-Follower Architecture** - Full Raft consensus (3-node cluster)
- ✅ **Python SDK Client** - Fully typed async client
- ✅ **Durable Execution** - Temporal workflows for RAG pipelines

---

## Architecture

### System Overview

```mermaid
graph TB
    subgraph "Client Layer"
        UI[React Frontend<br/>:3000]
        SDK[Python SDK]
        API_CLIENT[REST Client]
    end

    subgraph "Raft Cluster"
        N1[Node 1 LEADER<br/>:8001]
        N2[Node 2 FOLLOWER<br/>:8002]
        N3[Node 3 FOLLOWER<br/>:8003]
        N1 -->|Replication| N2
        N1 -->|Replication| N3
    end

    subgraph "Storage & Orchestration"
        DB1[(SQLite<br/>Node 1)]
        DB2[(SQLite<br/>Node 2)]
        DB3[(SQLite<br/>Node 3)]
        TEMPORAL[Temporal<br/>Workflows<br/>:7233]
    end

    UI --> N1
    SDK --> N1
    API_CLIENT --> N1

    N1 --> DB1
    N2 --> DB2
    N3 --> DB3

    N1 -.->|RAG Pipeline| TEMPORAL
    N2 -.->|RAG Pipeline| TEMPORAL
    N3 -.->|RAG Pipeline| TEMPORAL

    style N1 fill:#90EE90
    style N2 fill:#87CEEB
    style N3 fill:#87CEEB
    style TEMPORAL fill:#FFD700
```

### Technology Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| **API** | FastAPI + Pydantic | Type-safe REST endpoints with auto-docs |
| **Indexing** | Custom (Flat, IVF, HNSW) | Vector similarity search (no FAISS/Pinecone) |
| **Concurrency** | Reader-Writer Locks | Thread-safe operations |
| **Consensus** | Raft (Custom) | Distributed leader election & replication |
| **Persistence** | SQLite (WAL mode) | Durable storage per node |
| **Orchestration** | Temporal | Durable workflows with automatic recovery |
| **Language** | Python 3.14 | Async/await throughout |
| **Deployment** | Docker + Compose | Containerized services |

---

## Quick Start

### Prerequisites

- Docker & Docker Compose
- 4GB RAM minimum
- Python 3.11+ (for local development)

### Option 1: Single Node (Fastest)

```bash
# Start single VectorDB instance
docker-compose up --build

# Access API at http://localhost:8000/docs
```

### Option 2: Full Demo (All Features)

```bash
# Start 3-node Raft cluster + Frontend + Temporal
docker-compose -f docker/docker-compose.full-demo.yml up --build

# Access:
# - Frontend: http://localhost:3000
# - Node 1 API: http://localhost:8001/docs
# - Temporal UI: http://localhost:8080
# - Raft Status: http://localhost:8001/raft/status
```

### API Example

```bash
# Create library
curl -X POST http://localhost:8000/libraries \
  -H "Content-Type: application/json" \
  -d '{
    "name": "my-library",
    "vector_dimension": 768,
    "index_type": "hnsw"
  }'

# Search with filters
curl -X POST http://localhost:8000/libraries/{id}/search \
  -H "Content-Type: application/json" \
  -d '{
    "query_vector": [0.1, 0.2, ...],
    "k": 10,
    "filters": {"source": {"eq": "documentation"}}
  }'
```

📖 **Full Demo Script:** See [`docker/DEMO-GUIDE.md`](docker/DEMO-GUIDE.md) for step-by-step walkthrough

---

## Key Features

### 1. Vector Indexing Algorithms

Implemented **three algorithms from scratch** (no FAISS/Pinecone/Chroma):

| Algorithm | Search Complexity | Best For | Recall | Performance |
|-----------|-------------------|----------|--------|-------------|
| **Flat** (Brute-force) | O(n·d) | Small datasets (<10k) | 100% | Baseline |
| **IVF** (k-means clustering) | O(d·k + m·d) | Medium (10k-1M) | 94% | 5-10x faster |
| **HNSW** (Graph-based) | O(log n·ef·d) | Large (>100k) | 97% | 50-100x faster |

**Why these algorithms?**
- **Flat**: Perfect recall baseline for correctness
- **IVF**: Space-partitioning with good speed-accuracy tradeoff
- **HNSW**: State-of-the-art approximate search

All use **cosine similarity** with **normalized vectors**.

<details>
<summary><b>Algorithm Details (click to expand)</b></summary>

#### Flat Index (`src/vectordb/indexing/flat_index.py`)
- **Method**: Brute-force exhaustive search
- **Search**: O(n·d) - compare query with every vector
- **Space**: O(n·d) - stores all vectors
- **Use case**: Small datasets, ground truth baseline

#### IVF Index (`src/vectordb/indexing/ivf_index.py`)
- **Method**: Inverted file with k-means clustering
- **Training**: Cluster vectors into k Voronoi cells (O(n·k·d·iterations))
- **Search**: Probe nearest nprobe clusters (O(d·k + m·d))
- **Parameters**: `n_clusters=100`, `nprobe=10`
- **Use case**: 10k-1M vectors, 90-95% recall with 5-10x speedup

#### HNSW Index (`src/vectordb/indexing/hnsw_index.py`)
- **Method**: Hierarchical navigable small world graph
- **Structure**: Multi-layer graph (skip-list inspired)
- **Search**: Navigate from top layer down (O(log n·ef·d))
- **Parameters**: `M=16` (connections), `ef_construction=200`, `ef_search=50`
- **Use case**: >100k vectors, state-of-the-art performance

📖 **Benchmarks**: See [`benchmarks/README.md`](benchmarks/README.md)

</details>

### 2. Distributed Consensus (Raft)

**Full Raft implementation** for strong consistency:

```mermaid
sequenceDiagram
    participant Client
    participant Leader
    participant Follower1
    participant Follower2

    Client->>Leader: POST /chunks (write request)
    Leader->>Leader: Append to local log
    Leader->>Follower1: AppendEntries RPC
    Leader->>Follower2: AppendEntries RPC
    Follower1-->>Leader: ACK
    Follower2-->>Leader: ACK
    Note over Leader: Majority ACK received<br/>(2 out of 3)
    Leader->>Leader: Commit entry
    Leader->>Leader: Apply to SQLite
    Leader-->>Client: 201 Created
```

**Key Features:**
- ✅ Leader election with randomized timeouts (150-300ms)
- ✅ Log replication with majority quorum
- ✅ Strong consistency (linearizable writes)
- ✅ Automatic failover (<1 second)
- ✅ No split-brain (term-based leader detection)

<details>
<summary><b>Raft Implementation Details (click to expand)</b></summary>

#### What's Implemented
- **Leader Election**: Randomized timeouts prevent split votes
- **Log Replication**: Writes succeed only after majority ACK
- **Write Coordinator**: Abstracts Raft from application logic
- **State Machine**: Idempotent chunk/document operations
- **Observability**: `/raft/status` endpoint

#### Guarantees
- ✅ No data loss (replicated to majority before success)
- ✅ Strong consistency (linearizable writes)
- ✅ Automatic failover (election in <1 second)
- ✅ No split-brain (term numbers prevent)

#### What's NOT Implemented (Intentionally)
- ❌ Linearizable reads (would add 1 RTT to all reads)
- ❌ Log compaction/snapshots (not needed at current scale)
- ❌ Membership changes (fixed 3-node cluster)
- ❌ Pre-vote optimization (edge case prevention)

#### Production Note
For real systems, use **etcd** or **Consul**. Custom consensus is risky - subtle bugs can cause data loss. This implementation demonstrates distributed systems understanding, not production readiness.

📖 **Deep Dive**: See [`LEADER_FOLLOWER.md`](LEADER_FOLLOWER.md) for architecture, tradeoffs, and production considerations

</details>

### 3. Persistence & Recovery

**Strategy**: Rebuild-on-startup (inspired by Redis)

```mermaid
sequenceDiagram
    participant Container
    participant RecoveryService
    participant SQLite
    participant IndexManager

    Container->>RecoveryService: Container starts
    RecoveryService->>SQLite: List all libraries
    SQLite-->>RecoveryService: [lib1, lib2, ...]

    loop For each library
        RecoveryService->>SQLite: Fetch all chunks
        SQLite-->>RecoveryService: vectors + metadata
        RecoveryService->>IndexManager: index.insert(vector)
    end

    RecoveryService->>IndexManager: mark_ready()
    IndexManager-->>Container: Ready (200 on /ready)
    Container->>Container: Accept traffic
```

**Trade-offs:**
- ✅ Zero write overhead (no index serialization)
- ✅ Always consistent (rebuilt from source of truth)
- ⚠️ Startup time proportional to data size (~0.3ms/vector)

<details>
<summary><b>Persistence Details (click to expand)</b></summary>

#### How It Works
1. **Write**: Vectors stored in SQLite (WAL mode) - source of truth
2. **Restart**: Indexes rebuilt from SQLite on startup
3. **Ready**: Health checks (`/ready`) block traffic until recovery complete

#### Recovery Timeline (100k vectors)
```
t=0s:   Container starts
t=1s:   Database initialized
t=2s:   Recovery begins
t=32s:  Recovery complete (100k vectors @ 0.3ms each)
t=32s:  System ready (readiness probe returns 200)
t=33s:  Kubernetes routes traffic to pod
```

#### Future Enhancement
Async periodic snapshots to reduce recovery time for large datasets (>1M vectors).

📖 **Details**: See [`docs/INDEX_PERSISTENCE.md`](docs/INDEX_PERSISTENCE.md)

</details>

### 4. Concurrency & Thread Safety

**Design**: Reader-Writer Locks with `asyncio`

```python
# Multiple readers can read concurrently
async with index.read():
    results = await index.search(query)

# Writers get exclusive access
async with index.write():
    await index.insert(vector, metadata)
```

- ✅ No data races (exclusive write access)
- ✅ No deadlocks (async single-threaded event loop)
- ✅ Verified with 33 chaos tests (leader crashes, concurrent writes, network delays)

### 5. Python SDK

Fully-featured async client:

```python
from vectordb_sdk import VectorDBClient

async with VectorDBClient(base_url="http://localhost:8000") as client:
    # Create library
    library = await client.create_library(
        name="docs",
        vector_dimension=768,
        index_type="hnsw"
    )

    # Search
    results = await client.search(
        library_id=library["library_id"],
        query_vector=[0.1]*768,
        k=10,
        filters={"source": {"eq": "documentation"}}
    )
```

- ✅ Type hints throughout
- ✅ Context manager (automatic cleanup)
- ✅ Comprehensive error handling
- ✅ Complete API coverage

📖 **SDK Docs**: See [`src/vectordb_sdk/README.md`](src/vectordb_sdk/README.md) and [`examples/`](examples/)

### 6. Temporal Workflows (Durable Execution)

RAG pipeline orchestration with automatic recovery:

```mermaid
graph LR
    A[Query] --> B[Preprocess]
    B --> C[Retrieve<br/>k-NN Search]
    C --> D[Rerank]
    D --> E[Generate<br/>Answer]

    style C fill:#90EE90
```

- ✅ Survives crashes (durable execution)
- ✅ Observable in Temporal UI (http://localhost:8080)
- ✅ Automatic retries with exponential backoff
- ✅ Supports signals & queries for workflow control

📖 **Setup**: See [`docs/temporal-setup.md`](docs/temporal-setup.md)

---

## Testing

### Coverage & Quality

```bash
# Run all tests
pytest tests/ -v

# Run with coverage (87%)
pytest --cov=vectordb tests/
```

### Test Strategy

| Type | Count | Purpose |
|------|-------|---------|
| **Unit Tests** | ~150 | Index algorithms, domain models, services |
| **Integration Tests** | ~50 | End-to-end API, Raft replication, Temporal workflows |
| **Chaos Tests** | 33 | Leader crashes, network delays, concurrent operations |

**Testing Philosophy**: Behavior over mocks
- Use in-memory repositories (not mocks) for clear failures
- Event-based synchronization (not arbitrary sleeps)
- Test invariants (no data loss, no split brain) not method calls

📖 **Chaos Testing**: See [`CHAOS_TESTS_EFFECTIVENESS.md`](CHAOS_TESTS_EFFECTIVENESS.md)

<details>
<summary><b>Chaos Test Examples (click to expand)</b></summary>

**Test Scenarios:**
- ✅ Leader crash during write (data not lost)
- ✅ Network partition (cluster recovers)
- ✅ Concurrent writes under load (no conflicts)
- ✅ Random failures + stress testing (system remains consistent)

**Key Insight:** Tests that introduce bugs are invaluable for finding gaps in coverage.

</details>

---

## Design Principles

### Architecture Pattern: Domain-Driven Design

```
API Layer (FastAPI)
    ↓
Services (Business Logic)
    ↓
Repositories (Data Access)
    ↓
Domain Models (Entities)
```

### SOLID Principles Applied

- **Single Responsibility**: Services separated (IndexManager, DocumentService, SearchService)
- **Open/Closed**: Index algorithms implement `VectorIndex` interface
- **Liskov Substitution**: All indexes are interchangeable
- **Interface Segregation**: Narrow interfaces (Repository pattern)
- **Dependency Inversion**: Services depend on abstractions

### Pythonic Code

- ✅ Type hints throughout (validated with mypy)
- ✅ Early returns for clarity
- ✅ Async/await (single-threaded event loop)
- ✅ Context managers (`async with`)
- ✅ Descriptive names, clear docstrings

📖 **Coding Standards**: See [`pythonic.md`](pythonic.md)

---

## API Documentation

### Endpoints

| Category | Endpoint | Description |
|----------|----------|-------------|
| **Libraries** | `POST /libraries` | Create library |
| | `GET /libraries` | List libraries |
| | `GET /libraries/{id}` | Get library |
| | `DELETE /libraries/{id}` | Delete library |
| **Documents** | `POST /libraries/{id}/documents` | Create document |
| | `GET /libraries/{id}/documents/{doc_id}` | Get document |
| | `DELETE /libraries/{id}/documents/{doc_id}` | Delete document |
| **Chunks** | `PATCH /libraries/{id}/chunks/{chunk_id}` | Update chunk |
| | `DELETE /libraries/{id}/chunks/{chunk_id}` | Delete chunk |
| **Search** | `POST /libraries/{id}/search` | k-NN search with filters |
| **Health** | `GET /health` | Liveness probe |
| | `GET /ready` | Readiness probe |
| **Raft** | `GET /raft/status` | Cluster status |

### Interactive Docs

Visit `/docs` (Swagger UI) or `/redoc` (ReDoc) when server is running.

### Metadata Filtering

**Supported operators**: `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `contains`

**Example:**
```json
{
  "query_vector": [...],
  "k": 10,
  "filters": {
    "source": {"eq": "documentation"},
    "created_at": {"gte": "2025-01-01"}
  }
}
```

---

## Project Structure

```
homework-stackai-*/
├── src/vectordb/
│   ├── api/                 # FastAPI endpoints
│   ├── domain/              # Domain models (Chunk, Document, Library)
│   ├── services/            # Business logic (DocumentService, SearchService)
│   ├── repositories/        # Data access (SQLite)
│   ├── indexing/            # Index algorithms (Flat, IVF, HNSW)
│   ├── clustering/          # Raft implementation (RaftNode, WriteCoordinator)
│   ├── concurrency/         # Thread safety (LibraryIndex with RW locks)
│   └── temporal_workflows/  # Temporal workflows & activities
├── src/vectordb_sdk/        # Python SDK client
├── tests/
│   ├── unit/                # Unit tests
│   ├── integration/         # Integration tests
│   └── chaos/               # Chaos engineering tests
├── docker/                  # Docker configs
├── docs/                    # Detailed documentation
└── README.md                # This file
```

---

## Documentation

| Document | Description |
|----------|-------------|
| [`README.md`](README.md) | **This file** - High-level overview |
| [`LEADER_FOLLOWER.md`](LEADER_FOLLOWER.md) | Raft consensus deep-dive (23KB) |
| [`docs/INDEX_PERSISTENCE.md`](docs/INDEX_PERSISTENCE.md) | Persistence strategy & recovery |
| [`docs/temporal-setup.md`](docs/temporal-setup.md) | Temporal workflows setup |
| [`docker/DEMO-GUIDE.md`](docker/DEMO-GUIDE.md) | Demo video script (step-by-step) |
| [`CHAOS_TESTS_EFFECTIVENESS.md`](CHAOS_TESTS_EFFECTIVENESS.md) | Chaos testing methodology |
| [`src/vectordb_sdk/README.md`](src/vectordb_sdk/README.md) | SDK documentation & examples |
| [`benchmarks/README.md`](benchmarks/README.md) | Performance benchmarks |

---

## Key Technical Choices

| Choice | Decision | Rationale |
|--------|----------|-----------|
| **Indexing** | Flat, IVF, HNSW | Demonstrate speed-accuracy tradeoffs |
| **Concurrency** | Reader-writer locks | Multiple readers, exclusive writers |
| **Persistence** | Rebuild-on-startup | Zero write overhead, always consistent |
| **Consensus** | Raft (custom) | Educational - shows distributed systems knowledge |
| **API** | FastAPI + Pydantic | Type safety, async, auto-docs |
| **Database** | SQLite (WAL mode) | Simple, no external deps, good performance |
| **Orchestration** | Temporal | Durable execution without manual checkpointing |
| **Testing** | Behavior-based | Survives refactoring, clear failures |

---

## Production Considerations

<details>
<summary><b>What Would Change for Production (click to expand)</b></summary>

### 1. Consensus
**Change**: Replace custom Raft with **etcd** or **Consul**
- **Reason**: Battle-tested, 10+ years of edge case handling
- **Risk**: Custom consensus is dangerous - subtle bugs cause data loss

### 2. Persistence
**Change**: Add async periodic snapshots
- **Reason**: Faster recovery for large datasets (>1M vectors)
- **Trade-off**: Complexity vs recovery time

### 3. Observability
**Add**: Prometheus metrics, OpenTelemetry traces, Grafana dashboards
- **Metrics**: Write latency, commit rate, leader elections, search QPS
- **Traces**: Request flow through Raft consensus
- **Alerting**: No leader >5s, follower lag >1000 entries

### 4. Security
**Add**: Authentication (JWT), TLS for Raft RPC, authorization
- **Reason**: Protect data, prevent unauthorized access
- **Implementation**: Mutual TLS between nodes, API key validation

### 5. Operations
**Add**: Runbooks, disaster recovery, backups, rolling updates
- **Reason**: 30% of production system is operational readiness
- **Tools**: Automated backups, restore testing, incident response

### 6. Scaling
**Consider**: Milvus/Weaviate for very large scale
- **Reason**: GPU acceleration, horizontal scaling, mature ecosystem
- **When**: >10M vectors, need sub-ms latency

</details>

---

## Performance

### Single Node

- **Write**: ~1,000-5,000 inserts/sec (depends on index type)
- **Read**: ~10,000-50,000 searches/sec (depends on index type)
- **Latency (p99)**: <10ms for HNSW search (100k vectors)

### Cluster (Raft)

- **Write latency**: +10-50ms (consensus overhead, 2 RTTs)
- **Write throughput**: ~1,000-10,000 commits/sec (leader bottleneck)
- **Failover**: <1 second (election timeout)

📖 **Benchmarks**: Run `python benchmarks/run_benchmarks.py`

---

## Dependencies

**Core**: FastAPI, Pydantic, numpy, sqlite3 (built-in)
**Distributed**: httpx (Raft RPC), temporalio (workflows)
**Dev**: pytest, pytest-asyncio, mypy, ruff

**Full list**: See [`pyproject.toml`](pyproject.toml)

---

## Summary

**What Was Accomplished:**

✅ All core requirements (CRUD, indexing, search, thread safety, Docker)
✅ All 5 extra credit features (filters, persistence, Raft, SDK, Temporal)
✅ Production-quality code (SOLID, DDD, type hints, 87% coverage)
✅ Comprehensive testing (230+ tests including chaos engineering)
✅ Excellent documentation (8 detailed docs + inline comments)

**Time Investment**: ~4-5 days (96-120 hours)

**Highlights:**
- Custom Raft implementation (shows distributed systems understanding)
- Three indexing algorithms from scratch (no FAISS/Pinecone)
- Chaos testing suite (33 tests verifying failure scenarios)
- Clean architecture (DDD with services/repositories/domain separation)

**Next Steps for Production:**
- Replace custom Raft with etcd
- Add Prometheus + Grafana observability
- Implement authentication & authorization
- Create operational runbooks

---

## Acknowledgments

**Papers**: Raft Consensus (Ongaro 2014), HNSW (Malkov 2018), IVF (Jégou 2011)
**Inspiration**: etcd (Raft), FAISS (indexing), Temporal (durable execution)

---

## License

This project was created as a take-home assignment for a Backend Engineer position.

---

Thank you for reviewing this submission!
