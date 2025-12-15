# Full Demo Setup - Complete Vector DB with Raft + Temporal

This setup demonstrates **ALL** the extra credit features in one comprehensive demo!

## What's Included

✅ **3-Node Raft Cluster** (Leader-Follower Architecture)
- Distributed consensus
- Leader election
- Automatic failover
- Data replication

✅ **Frontend UI** (http://localhost:3000)
- Upload documents
- Browse libraries
- Visual interface

✅ **Temporal Durable Execution** (http://localhost:8080)
- RAG workflow orchestration
- Observable in Temporal UI
- Survives crashes

✅ **Full Vector DB Features**
- Metadata filtering
- kNN search
- CRUD operations
- Persistence

---

## Quick Start

### 1. Start Everything

```bash
# From project root
docker-compose -f docker/docker-compose.full-demo.yml up --build
```

This starts:
- 3 VectorDB nodes (ports 8001, 8002, 8003)
- Frontend (port 3000)
- Temporal server + UI + worker (ports 7233, 8080)
- PostgreSQL for Temporal (port 5432)

### 2. Wait for Services (~30 seconds)

Watch for these logs:
```
✅ vectordb-node-1 | Leader elected: node-1
✅ temporal-server  | Temporal server started
✅ temporal-worker  | Worker started on task queue
```

### 3. Access the Demo

- **Frontend**: http://localhost:3000
- **Node 1 API**: http://localhost:8001
- **Node 2 API**: http://localhost:8002
- **Node 3 API**: http://localhost:8003
- **Temporal UI**: http://localhost:8080
- **Raft Status**: http://localhost:8001/raft/status

---

## Demo Script (For Video)

### Part 1: Show the Cluster (30 seconds)

```bash
# Check Raft status - shows which node is leader
curl http://localhost:8001/raft/status | jq .
curl http://localhost:8002/raft/status | jq .
curl http://localhost:8003/raft/status | jq .
```

**What to say:**
> "We have a 3-node Raft cluster running. Node-1 is the leader, handling all writes.
> The other nodes are followers that replicate data for high availability."

### Part 2: Create Data Through Leader (1 minute)

```bash
# Create a library (write goes through Raft consensus)
curl -X POST http://localhost:8001/libraries \
  -H "Content-Type: application/json" \
  -d '{
    "name": "demo-library",
    "description": "Demo for homework",
    "vector_dimension": 384,
    "index_type": "flat"
  }' | jq .

# Save library_id from response
export LIB_ID="<paste-library-id>"

# Create a document
curl -X POST "http://localhost:8001/libraries/$LIB_ID/documents" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Raft Consensus",
    "content": "Raft is a consensus algorithm for managing replicated logs",
    "metadata": {"author": "Demo", "year": 2024}
  }' | jq .
```

**What to say:**
> "I'm creating data through the leader. This write goes through Raft consensus -
> the leader replicates it to followers before committing. This ensures strong consistency."

### Part 3: Verify Replication (30 seconds)

```bash
# Check data is on ALL nodes
curl http://localhost:8001/libraries | jq .
curl http://localhost:8002/libraries | jq .
curl http://localhost:8003/libraries | jq .
```

**What to say:**
> "The data is now replicated to all 3 nodes. Any node can serve reads,
> ensuring high availability and read scalability."

### Part 4: Demonstrate Failover (1 minute)

```bash
# Kill the leader
docker stop vectordb-node-1

# Wait 2 seconds for re-election
sleep 2

# Check new leader elected
curl http://localhost:8002/raft/status | jq .

# System still works! Write to new leader
curl -X POST "http://localhost:8002/libraries/$LIB_ID/documents" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "System Survived!",
    "content": "Leader failed but cluster continues operating"
  }' | jq .

# Restart node-1
docker start vectordb-node-1
```

**What to say:**
> "I just killed the leader. Watch - within seconds, a new leader is elected automatically.
> The cluster continues operating without downtime. When I restart node-1, it rejoins as a follower.
> This is true high availability!"

### Part 5: Frontend Demo (1 minute)

1. Open http://localhost:3000
2. Click "Upload Documents"
3. Upload a ZIP or text file
4. Show documents appear in library
5. Search with metadata filters

**What to say:**
> "The frontend provides a user-friendly interface. I can upload documents as ZIP files,
> browse libraries, and search with metadata filters. All operations go through the
> distributed cluster we just demonstrated."

### Part 6: Temporal Durable Execution (1 minute)

```bash
# Trigger a RAG workflow (make sure you have the endpoint)
curl -X POST http://localhost:8001/workflows/rag \
  -H "Content-Type: application/json" \
  -d '{
    "library_id": "'$LIB_ID'",
    "query": "What is Raft consensus?",
    "k": 3
  }' | jq .
```

Then open http://localhost:8080 and show:
- Workflow running
- Activities executing (embedding → search → rerank → answer)
- History and results

**What to say:**
> "I've triggered a RAG workflow using Temporal. This orchestrates the complete
> query pipeline: embedding generation, vector search, reranking, and answer generation.
> In the Temporal UI, you can see each activity executing. Even if the server crashes,
> Temporal ensures the workflow completes. This is durable execution."

### Part 7: Metadata Filtering (30 seconds)

```bash
# Search with metadata filters
curl -X POST "http://localhost:8001/libraries/$LIB_ID/search" \
  -H "Content-Type: application/json" \
  -d '{
    "query_vector": [0.1, 0.2, ...],  # Use actual embedding
    "k": 5,
    "filters": {
      "year": {"gte": 2024},
      "author": "Demo"
    }
  }' | jq .
```

**What to say:**
> "The system supports advanced metadata filtering with operators like gte, lt, in, contains.
> Here I'm searching for documents from 2024 by a specific author."

---

## Clean Up

```bash
# Stop and remove everything
docker-compose -f docker/docker-compose.full-demo.yml down -v
```

---

## Troubleshooting

### Services won't start

```bash
# Check if ports are in use
lsof -i :3000,8001,8002,8003,8080,7233,5432

# View logs
docker-compose -f docker/docker-compose.full-demo.yml logs -f
```

### Leader not elected

```bash
# Check Raft logs
docker logs vectordb-node-1 | grep -i "leader\|election"
docker logs vectordb-node-2 | grep -i "leader\|election"
docker logs vectordb-node-3 | grep -i "leader\|election"
```

### Temporal worker not connecting

```bash
# Check worker logs
docker logs temporal-worker

# Verify Temporal health
curl http://localhost:7233/healthcheck
```

---

## Architecture Diagram

```
┌─────────────────┐
│   Frontend      │  http://localhost:3000
│   (Nginx)       │
└────────┬────────┘
         │
    ┌────┴────────────────────┐
    │                         │
    ▼                         ▼
┌─────────┐              ┌─────────┐
│ Node-1  │◄────Raft────►│ Node-2  │
│ Leader  │     Consensus│ Follower│
└────┬────┘              └────┬────┘
     │                        │
     │    ┌─────────┐         │
     └────►│ Node-3  │◄────────┘
          │ Follower│
          └────┬────┘
               │
          ┌────▼──────┐
          │ Temporal  │
          │  Worker   │
          └────┬──────┘
               │
          ┌────▼──────┐
          │ Temporal  │  http://localhost:8080
          │  Server   │
          └───────────┘
```

---

## Key Points for Demo

✅ **Distributed**: 3 real nodes communicating over network
✅ **Consistent**: Writes go through Raft consensus
✅ **Available**: Survives node failures
✅ **Durable**: Temporal ensures workflow completion
✅ **Complete**: Shows all extra credit features
✅ **Production-like**: Real Docker containers, real network

This is a COMPREHENSIVE demonstration of a production-ready distributed vector database!
