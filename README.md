# Vector Database - REST API

A Vector Database implementing distributed consensus, multiple indexing algorithms, and durable execution.

---

## What's Implemented

**Core:**
- CRUD operations for libraries, documents, and chunks
- Three vector indexing algorithms (Flat, IVF, HNSW) - **from scratch, no FAISS/Pinecone**
- k-NN search with metadata filtering
- Thread-safe concurrent operations (reader-writer locks)
- REST API with FastAPI + Pydantic

**Extra Credit (all done):**
- Full Raft consensus (3-node cluster, leader election, log replication)
- Persistence (SQLite + rebuild-on-startup)
- Python SDK (async, fully typed)
- Temporal workflows (durable RAG pipelines)

**Additional:**
- React web UI for library management and search
- Terraform infrastructure (AWS EKS, ECR, RDS for Temporal)

---

## Quick Start

```bash
# Single node
docker-compose up --build
# → http://localhost:8000/docs

# Full cluster (3 nodes + frontend + Temporal + chaos monkey)
docker-compose -f docker/docker-compose.full-demo.yml up --build
# → http://localhost:3000
```

---

## Architecture

```mermaid
graph TB
    subgraph "Raft Cluster"
        N1[Node 1 LEADER :8001]
        N2[Node 2 FOLLOWER :8002]
        N3[Node 3 FOLLOWER :8003]
        N1 -->|Replication| N2
        N1 -->|Replication| N3
    end

    N1 --> DB1[(SQLite)]
    N2 --> DB2[(SQLite)]
    N3 --> DB3[(SQLite)]

    style N1 fill:#90EE90
    style N2 fill:#87CEEB
    style N3 fill:#87CEEB
```

**Stack:** Python 3.14, FastAPI, SQLite, asyncio

---

## Key Technical Decisions

### 1. Indexing Algorithms

Three algorithms from scratch:

| Algorithm | Complexity | Recall | Use Case |
|-----------|-----------|--------|----------|
| Flat | O(n·d) | 100% | <10k vectors |
| IVF | O(d·k + m·d) | ~94% | 10k-1M vectors |
| HNSW | O(log n·ef·d) | ~97% | >100k vectors |

**Why these three?**
- **Flat**: Perfect recall baseline - verifies other algorithms are correct
- **IVF**: Classic industry approach (used in FAISS) - demonstrates clustering-based indexing
- **HNSW**: State-of-the-art (best recall-speed tradeoff) - shows understanding of graph-based methods

**Where each shines:**
- Flat: Small datasets, when accuracy is critical
- IVF: Production systems with 100k-1M vectors (good balance)
- HNSW: Large-scale search engines, recommendation systems (billions of vectors)

**Not chosen:**
- **LSH** (Locality-Sensitive Hashing): Lower recall, harder to tune parameters
- **Product Quantization**: Memory-efficient but complex, better as HNSW enhancement

**Similarity metric:** All indexes use cosine similarity with **pre-normalization** - vectors are L2-normalized at insert time and queries at search time, allowing cosine similarity to be computed as a simple dot product (`dot(a,b)` instead of `dot(a,b) / (||a|| * ||b||)`). This provides significant performance improvement by avoiding repeated norm calculations during search.

Implementations: [`src/vectordb/indexing/`](https://github.com/allan-simon/stackai-homework/tree/master/src/vectordb/indexing)

**Performance:** See [`benchmarks/README.md`](benchmarks/README.md) for detailed benchmarks and [`VECTORIZATION_RESULTS.md`](VECTORIZATION_RESULTS.md) for optimization results.

### 2. Distributed Consensus (Raft)

```mermaid
sequenceDiagram
    Client->>Leader: Write
    Leader->>Followers: AppendEntries
    Followers-->>Leader: ACK (2/3)
    Leader->>SQLite: Commit
    Leader-->>Client: Success
```

Full Raft with:
- Leader election (randomized timeouts)
- Log replication (majority quorum)
- Strong consistency (linearizable writes)
- Automatic failover (<1 second)

Intentionally skipped: linearizable reads, log compaction, dynamic membership (not needed at current scale).

Details: [`docs/LEADER_FOLLOWER.md`](docs/LEADER_FOLLOWER.md) - includes design decisions, what's missing, why custom Raft is educational but not production-ready.

### 3. Persistence

Rebuild-on-startup (like Redis):
- Vectors in SQLite (source of truth)
- Indexes rebuilt from DB on startup
- `/ready` endpoint blocks traffic during recovery

**Trade-off:** Zero write overhead vs startup time (~0.3ms/vector → 30s for 100k vectors).

### 4. Concurrency

Reader-writer locks with asyncio:
```python
async with index.read():    # Multiple concurrent readers
    results = await index.search(query)

async with index.write():   # Exclusive writer
    await index.insert(vector)
```

Async over threading: simpler reasoning, no GIL, fits FastAPI.

### 5. Durable Execution (Temporal)

Temporal orchestrates RAG (Retrieval-Augmented Generation) pipelines with automatic recovery:

**Workflow implemented:** Query preprocessing → Vector search → Reranking → Answer generation

**Why Temporal:**
- Durable execution: survives crashes without manual checkpointing
- Automatic retries with exponential backoff
- Observable: workflow history visible in Temporal UI
- Testable: deterministic replay for debugging

**Use case:** Long-running document processing pipelines where individual steps might fail (API timeouts, rate limits, etc.) but the overall workflow must complete.

Details: [`docs/TEMPORAL.md`](docs/TEMPORAL.md)

---

## Testing

```bash
pytest tests/ -v                    # 96 tests
pytest --cov=vectordb tests/        # 87% coverage
```

- **Unit**: Algorithms, models, services
- **Integration**: API flows, Raft, Temporal
- **Chaos** (33 tests): Leader crashes, partitions, concurrent writes

Approach: behavior over mocks, test invariants not implementation.

---

## Design

```
API (FastAPI) → Services → Repositories → Domain Models
```

SOLID principles, DDD architecture, type hints throughout.

<details>
<summary><b>Examples of SOLID and DDD in practice</b></summary>

### Single Responsibility Principle
Each service has one job:
- `SearchService`: Only handles k-NN search logic
- `DocumentService`: Only handles document lifecycle
- `IndexManager`: Only manages index instances

### Open/Closed Principle
```python
class VectorIndex(ABC):  # Interface
    @abstractmethod
    async def search(self, query: np.ndarray, k: int) -> list[tuple[float, ChunkId]]:
        pass

class FlatIndex(VectorIndex):  # Implementation 1
class IVFIndex(VectorIndex):   # Implementation 2
class HNSWIndex(VectorIndex):  # Implementation 3
```
New algorithms can be added without modifying existing code.

### Liskov Substitution
All index implementations are interchangeable:
```python
index: VectorIndex = get_index(library.index_type)  # Could be any implementation
results = await index.search(query, k=10)  # Works for all
```

### Interface Segregation
```python
class ChunkRepository(ABC):
    @abstractmethod
    async def create(self, chunk: Chunk) -> Chunk: pass
    @abstractmethod
    async def get_by_id(self, chunk_id: ChunkId) -> Chunk | None: pass
    # Only methods that make sense for chunks
```

### Dependency Inversion
Services depend on abstractions, not concrete implementations:
```python
class DocumentService:
    def __init__(
        self,
        doc_repo: DocumentRepository,  # Abstract interface
        chunk_repo: ChunkRepository,   # Abstract interface
    ):
        self.doc_repo = doc_repo
        self.chunk_repo = chunk_repo
```

### Domain-Driven Design Layers
- **Domain** (`domain/`): Pure business objects (`Chunk`, `Document`, `Library`)
- **Services** (`services/`): Business logic (orchestration, validation)
- **Repositories** (`repositories/`): Data access abstraction
- **API** (`api/`): HTTP interface (thin layer, delegates to services)

Example flow:
```
POST /libraries/{id}/documents
  → API endpoint validates request
  → Calls DocumentService.create_document()
    → Service orchestrates: validate, create doc, create chunks
    → Calls DocumentRepository.create() and ChunkRepository.create()
      → Repository persists to SQLite
  → Returns HTTP response
```

</details>

---

## Structure

```
src/
├── ingestion/           # Document ingestion service
│   ├── api/             # Ingestion endpoints
│   ├── services/        # Upload, chunking
│   ├── storage/         # File storage (S3)
│   └── workflows/       # Temporal ingestion workflows
├── vectordb/            # Core database
│   ├── api/             # FastAPI endpoints
│   ├── clustering/      # Raft consensus
│   ├── concurrency/     # Thread safety
│   ├── domain/          # Models, exceptions
│   ├── indexing/        # Flat, IVF, HNSW
│   ├── repositories/    # Data access
│   ├── resilience/      # Recovery, health
│   ├── services/        # Business logic
│   ├── storage/         # Database layer
│   └── workflows/       # Temporal workflows
├── vectordb_sdk/        # Python client
└── web/                 # React UI

tests/
├── unit/
├── integration/
└── chaos/

terraform/               # AWS infrastructure (EKS, ECR, RDS)
docker/                  # Docker configs
```

---

## Documentation

- [`docs/LEADER_FOLLOWER.md`](docs/LEADER_FOLLOWER.md) - Raft deep-dive (23KB)
- [`docs/INDEX_PERSISTENCE.md`](docs/INDEX_PERSISTENCE.md) - Persistence details
- [`docker/DEMO-GUIDE.md`](docker/DEMO-GUIDE.md) - Demo script
- [`src/vectordb_sdk/README.md`](src/vectordb_sdk/README.md) - SDK docs

---

## What Would Change for Production

- Replace custom Raft with etcd/Consul (consensus is hard, use battle-tested)
- Add periodic snapshots (faster recovery at scale)
- Prometheus + Grafana (observability)
- Auth (JWT) + TLS for Raft RPC
- Consider Milvus/Weaviate for >10M vectors (GPU acceleration)

---

## Known Limitations

**Orphaned Documents:** If document ingestion fails after creating a document but before adding chunks, the empty document remains in the database. A background cleanup service could detect and remove documents with no chunks after a grace period (e.g., 1 hour), but this is not currently implemented. Manual cleanup via DELETE `/api/v1/documents/{id}` is required.

---

## Summary

- 87% coverage, 96 tests including 33 chaos tests
- Custom Raft implementation
- Three algorithms from scratch

Time: ~4 days

References: See [`BIBLIOGRAPHY.md`](BIBLIOGRAPHY.md) for papers, blog posts, and code references
