# Temporal Workflows

Temporal provides durable execution for long-running workflows.

---

## What Was Implemented

### RAG Pipeline Workflow

**Flow:** Query preprocessing → Vector search → Reranking → Answer generation

**Implementation:** `src/vectordb/workflows/rag_workflow.py`

Each step is a Temporal activity that can fail and retry independently. If a worker crashes mid-workflow, Temporal resumes from the last checkpoint.

---

## Why Temporal

**Problem:** Long-running document processing has many failure points:
- External API timeouts (embedding services)
- Rate limits
- Worker crashes
- Network issues

**Solution:** Temporal provides:
- Automatic retries with exponential backoff
- Durable execution (survives crashes)
- Observable workflow history
- Deterministic replay for debugging

---

## Architecture

**Local (Docker Compose):**
- Temporal server runs in container
- Uses in-memory SQLite
- Good for demos and testing

**Production (Kubernetes):**
- Helm chart deploys Temporal server
- PostgreSQL RDS for persistence
- Custom worker pods run workflow code
- Temporal UI for observability

---

## Demo

Start full demo stack:
```bash
docker-compose -f docker/docker-compose.full-demo.yml up
```

Access Temporal UI: http://localhost:8080

You'll see workflow executions with history of each step, retries, and timing.

---

## Testing

Temporal workflows are tested in `tests/integration/test_temporal_workflows.py`:
- Workflow execution
- Activity retries
- Error handling
- Timeout handling
