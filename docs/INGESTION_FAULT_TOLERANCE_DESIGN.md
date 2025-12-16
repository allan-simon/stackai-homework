# Ingestion Fault Tolerance Improvements - Design Document

## Overview

This document describes three critical improvements to ingestion fault tolerance:
1. **Idempotency keys** - Prevent duplicate operations on retry
2. **Extended SDK retry scope** - Retry more error types
3. **Orphaned document cleanup** - Clean up failed ingestions

---

## 1. Idempotency Keys

### Problem
When clients retry operations after timeout or failure, they may create duplicate documents/chunks because the system has no way to detect "this operation was already processed."

### Solution Design

#### 1.1 Idempotency Key Format
```python
# Client-generated UUID v4
idempotency_key: str = "ing_abc123..."  # Prefix: "ing_" for ingestion operations

# Scoped to operation type + library/document
# Example: create_document in library-123
# Example: create_chunk in document-456
```

#### 1.2 Storage Schema
Add new table: `idempotency_keys`

```sql
CREATE TABLE idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL,  -- "create_document", "create_chunk", "create_library"
    resource_id TEXT NOT NULL,     -- document_id, chunk_id, or library_id
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL       -- TTL: 24 hours
);

CREATE INDEX idx_idempotency_expires ON idempotency_keys(expires_at);
```

#### 1.3 API Changes

**Request:**
```python
# Optional header
POST /api/v1/libraries/{library_id}/documents
Headers:
  Idempotency-Key: ing_abc123...

Body: {
  "title": "...",
  "content": "..."
}
```

**Response:**
```python
# If idempotency key already used:
HTTP 200 OK (not 409 Conflict - operation succeeded before)
{
  "document_id": "...",  # Return existing resource
  "idempotent": true     # Flag indicating this was cached response
}

# If new operation:
HTTP 201 Created
{
  "document_id": "...",
  "idempotent": false
}
```

#### 1.4 Raft Integration

**Critical: Idempotency check MUST happen in state machine (after Raft commit)**

```python
# In RaftStateMachine._apply_create_document():
async def _apply_create_document(self, command: dict[str, Any]) -> None:
    document_id = command["document_id"]
    idempotency_key = command.get("idempotency_key")

    # 1. Check if document already exists (existing behavior)
    existing_doc = await self.document_repo.get_by_id(document_id)
    if existing_doc:
        return  # Idempotent by document_id

    # 2. Check idempotency key (NEW)
    if idempotency_key:
        existing_key = await self.idempotency_repo.get(idempotency_key)
        if existing_key:
            logger.info(f"Duplicate operation detected: {idempotency_key}")
            return  # Already processed

    # 3. Create document
    document = Document(...)
    await self.document_repo.create(document)

    # 4. Store idempotency key
    if idempotency_key:
        await self.idempotency_repo.store(
            key=idempotency_key,
            operation="create_document",
            resource_id=document_id,
            ttl_hours=24
        )
```

#### 1.5 SDK Client Changes

```python
class VectorDBClient:
    def __init__(self, base_url: str, generate_idempotency_keys: bool = True):
        self.generate_idempotency_keys = generate_idempotency_keys

    async def create_document(
        self,
        library_id: str,
        title: str,
        content: str,
        idempotency_key: str | None = None,
        **kwargs
    ) -> dict[str, Any]:
        # Auto-generate if enabled and not provided
        if self.generate_idempotency_keys and not idempotency_key:
            idempotency_key = f"ing_{uuid.uuid4()}"

        headers = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        response = await self._request(
            "POST",
            f"/api/v1/libraries/{library_id}/documents",
            json={"title": title, "content": content, **kwargs},
            headers=headers
        )
        return response
```

#### 1.6 Temporal Workflow Changes

```python
# In chunk_files activity:
async with VectorDBClient(vectordb_url, generate_idempotency_keys=True) as client:
    # SDK auto-generates idempotency key
    doc = await client.create_document(
        library_id=library_id,
        title=file_path,
        content=content,
    )
    # If activity retries, same document won't be created twice
```

#### 1.7 TTL and Cleanup

- **TTL:** 24 hours (configurable)
- **Cleanup:** Background task runs hourly, deletes expired keys
- **Rationale:** 24h is enough for client retries, keeps table small

---

## 2. Extended SDK Retry Scope

### Problem
SDK only retries `NotLeaderError` (503). Other transient failures (network timeouts, 500 errors, connection failures) are not retried, causing unnecessary workflow failures.

### Solution Design

#### 2.1 Retryable Error Types

**Add retries for:**
1. **5xx Server Errors** (500, 502, 503, 504)
   - Includes existing NotLeaderError (503 with specific message)
   - Adds generic server errors

2. **Network Errors**
   - `httpx.ConnectError` - Connection refused/failed
   - `httpx.TimeoutException` - Request timeout
   - `httpx.ReadTimeout` - Response timeout

3. **Rate Limiting** (optional)
   - `429 Too Many Requests` - With exponential backoff

**Do NOT retry:**
- 4xx Client Errors (400, 404, 409, etc.) - Permanent errors
- Authentication errors (401, 403) - Client must fix auth

#### 2.2 Retry Configuration

```python
@dataclass
class RetryConfig:
    """Configuration for SDK retry behavior"""
    max_attempts: int = 3
    initial_delay: float = 0.5  # 500ms
    max_delay: float = 10.0     # 10s
    exponential_base: float = 2.0

    # Retry on leader change (existing behavior)
    retry_on_leader_change: bool = True

    # Retry on server errors (NEW)
    retry_on_server_error: bool = True

    # Retry on network errors (NEW)
    retry_on_network_error: bool = True

    # Retry on rate limiting (NEW)
    retry_on_rate_limit: bool = True
```

#### 2.3 Implementation

```python
class VectorDBClient:
    def __init__(
        self,
        base_url: str,
        retry_config: RetryConfig | None = None,
        **kwargs
    ):
        self.retry_config = retry_config or RetryConfig()

    async def _retry_with_backoff(
        self,
        operation: Callable[[], Awaitable[T]],
        operation_name: str,
    ) -> T:
        """Unified retry logic for all error types"""
        last_error = None

        for attempt in range(1, self.retry_config.max_attempts + 1):
            try:
                return await operation()

            except httpx.HTTPStatusError as e:
                # Check if retryable
                if self._is_retryable_http_error(e):
                    last_error = e
                    if attempt < self.retry_config.max_attempts:
                        delay = self._calculate_backoff(attempt, e)
                        logger.warning(
                            f"{operation_name} failed (attempt {attempt}): {e.response.status_code}. "
                            f"Retrying in {delay:.2f}s..."
                        )
                        await asyncio.sleep(delay)

                        # Leader discovery for NotLeaderError
                        if e.response.status_code == 503 and "not the leader" in e.response.text.lower():
                            await self._discover_and_update_leader()
                    continue
                else:
                    # Non-retryable HTTP error
                    raise

            except (httpx.ConnectError, httpx.TimeoutException, httpx.ReadTimeout) as e:
                # Network errors
                if self.retry_config.retry_on_network_error:
                    last_error = e
                    if attempt < self.retry_config.max_attempts:
                        delay = self._calculate_backoff(attempt)
                        logger.warning(
                            f"{operation_name} failed (attempt {attempt}): {type(e).__name__}. "
                            f"Retrying in {delay:.2f}s..."
                        )
                        await asyncio.sleep(delay)
                    continue
                else:
                    raise

        # All retries exhausted
        raise last_error

    def _is_retryable_http_error(self, error: httpx.HTTPStatusError) -> bool:
        """Determine if HTTP error is retryable"""
        status = error.response.status_code

        # 5xx server errors
        if 500 <= status < 600:
            return self.retry_config.retry_on_server_error

        # 429 rate limiting
        if status == 429:
            return self.retry_config.retry_on_rate_limit

        return False

    def _calculate_backoff(self, attempt: int, error: Exception | None = None) -> float:
        """Calculate exponential backoff delay"""
        delay = self.retry_config.initial_delay * (self.retry_config.exponential_base ** (attempt - 1))
        delay = min(delay, self.retry_config.max_delay)

        # For 429, check Retry-After header
        if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429:
            retry_after = error.response.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = max(delay, int(retry_after))

        return delay
```

#### 2.4 Apply to All Write Operations

```python
async def create_document(self, library_id: str, **kwargs) -> dict:
    return await self._retry_with_backoff(
        operation=lambda: self._create_document_impl(library_id, **kwargs),
        operation_name=f"create_document(library={library_id})"
    )

async def create_chunk(self, document_id: str, **kwargs) -> dict:
    return await self._retry_with_backoff(
        operation=lambda: self._create_chunk_impl(document_id, **kwargs),
        operation_name=f"create_chunk(document={document_id})"
    )
```

---

## 3. Orphaned Document Cleanup

### Problem
When ingestion fails after document creation but before chunk indexing, orphaned documents remain in the database (documents with 0 chunks). They waste space and clutter the database.

### Solution Design

#### 3.1 Detection Strategy

**Orphaned document criteria:**
1. Document has `chunk_ids = []` (empty list)
2. Document created > 1 hour ago (grace period for ongoing ingestion)
3. Not currently being processed (check Temporal workflow status)

#### 3.2 Implementation Options

**Option A: Background Task (RECOMMENDED)**
- Runs every hour via scheduled task
- Scans for orphaned documents
- Deletes those older than TTL (default: 24 hours)

**Option B: API Endpoint**
- Manual cleanup via API call: `POST /api/v1/admin/cleanup`
- Useful for testing and one-off cleanups

**Option C: Raft-based Cleanup**
- Add cleanup logic to Raft state machine
- Periodic check during log compaction
- More complex, not recommended initially

**Chosen: Option A + B (background task + API endpoint)**

#### 3.3 Repository Method

```python
# In DocumentRepository
async def find_orphaned_documents(
    self,
    older_than_hours: int = 1,
    limit: int = 100
) -> list[Document]:
    """Find documents with no chunks older than threshold"""
    sql = """
        SELECT * FROM documents
        WHERE (SELECT COUNT(*) FROM json_each(chunk_ids)) = 0
          AND datetime(created_at) < datetime('now', '-{hours} hours')
        ORDER BY created_at ASC
        LIMIT {limit}
    """.format(hours=older_than_hours, limit=limit)

    async with self.db.connection() as conn:
        cursor = await conn.execute(sql)
        rows = await cursor.fetchall()
        return [self._row_to_document(row) for row in rows]

async def delete_batch(self, document_ids: list[str]) -> int:
    """Delete multiple documents by ID"""
    if not document_ids:
        return 0

    placeholders = ",".join("?" * len(document_ids))
    sql = f"DELETE FROM documents WHERE document_id IN ({placeholders})"

    async with self.db.connection() as conn:
        cursor = await conn.execute(sql, document_ids)
        await conn.commit()
        return cursor.rowcount
```

#### 3.4 Background Task

```python
# In src/vectordb/services/cleanup_service.py
import asyncio
import logging
from datetime import timedelta

logger = logging.getLogger(__name__)

class CleanupService:
    """Background service for cleaning up orphaned resources"""

    def __init__(
        self,
        document_repo: DocumentRepository,
        orphan_ttl_hours: int = 24,
        check_interval_seconds: int = 3600,  # 1 hour
    ):
        self.document_repo = document_repo
        self.orphan_ttl_hours = orphan_ttl_hours
        self.check_interval_seconds = check_interval_seconds
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        """Start background cleanup task"""
        if self._running:
            return

        self._running = True
        self._task = asyncio.create_task(self._cleanup_loop())
        logger.info(f"Cleanup service started (interval={self.check_interval_seconds}s)")

    async def stop(self) -> None:
        """Stop background cleanup task"""
        if not self._running:
            return

        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        logger.info("Cleanup service stopped")

    async def _cleanup_loop(self) -> None:
        """Main cleanup loop"""
        while self._running:
            try:
                await self._cleanup_orphaned_documents()
            except Exception as e:
                logger.error(f"Cleanup error: {e}", exc_info=True)

            # Wait for next interval
            await asyncio.sleep(self.check_interval_seconds)

    async def _cleanup_orphaned_documents(self) -> None:
        """Find and delete orphaned documents"""
        batch_size = 100
        total_deleted = 0

        while True:
            # Find batch of orphaned documents
            orphaned = await self.document_repo.find_orphaned_documents(
                older_than_hours=self.orphan_ttl_hours,
                limit=batch_size
            )

            if not orphaned:
                break

            # Delete batch
            doc_ids = [doc.document_id for doc in orphaned]
            deleted = await self.document_repo.delete_batch(doc_ids)
            total_deleted += deleted

            logger.info(f"Cleaned up {deleted} orphaned documents (batch)")

            # If we got less than batch_size, we're done
            if len(orphaned) < batch_size:
                break

        if total_deleted > 0:
            logger.info(f"Cleanup complete: {total_deleted} orphaned documents deleted")
```

#### 3.5 API Endpoint (Optional)

```python
# In src/vectordb/api/v1/admin.py
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/admin", tags=["admin"])

@router.post("/cleanup")
async def trigger_cleanup(
    cleanup_service: Annotated[CleanupService, Depends(get_cleanup_service)]
) -> dict:
    """Manually trigger cleanup of orphaned documents"""
    count = await cleanup_service._cleanup_orphaned_documents()
    return {"deleted": count, "status": "success"}
```

#### 3.6 Integration with Server Startup

```python
# In src/vectordb/api/main.py
from vectordb.services.cleanup_service import CleanupService

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    cleanup_service = CleanupService(
        document_repo=document_repo,
        orphan_ttl_hours=24,
        check_interval_seconds=3600,
    )
    await cleanup_service.start()

    yield

    # Shutdown
    await cleanup_service.stop()

app = FastAPI(lifespan=lifespan)
```

---

## Testing Strategy

### 1. Idempotency Keys

**Test cases:**
- Duplicate document creation with same idempotency key → returns existing
- Duplicate chunk creation with same idempotency key → returns existing
- Expired idempotency key → allows re-creation
- Idempotency key across Raft leader change → still works
- Concurrent requests with same key → only one succeeds

### 2. SDK Retry Scope

**Test cases:**
- 500 Internal Server Error → retries 3 times with backoff
- Network connection timeout → retries 3 times
- 429 Rate Limit with Retry-After header → respects header
- 404 Not Found → does NOT retry (permanent error)
- 503 with "not the leader" → discovers new leader + retries

### 3. Orphaned Document Cleanup

**Test cases:**
- Creates orphaned documents → cleanup deletes them after TTL
- Recent orphaned documents → NOT deleted (grace period)
- Documents with chunks → NOT deleted
- Cleanup respects batch size
- Cleanup service can be started/stopped

---

## Deployment Considerations

### Database Migration

```sql
-- Migration: Add idempotency_keys table
CREATE TABLE IF NOT EXISTS idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_idempotency_expires ON idempotency_keys(expires_at);
```

### Configuration

```yaml
# config.yaml
vectordb:
  idempotency:
    enabled: true
    ttl_hours: 24

  cleanup:
    enabled: true
    orphan_ttl_hours: 24
    check_interval_seconds: 3600

  sdk_retry:
    max_attempts: 3
    initial_delay: 0.5
    max_delay: 10.0
    retry_on_server_error: true
    retry_on_network_error: true
```

### Backwards Compatibility

- Idempotency keys are **optional** (existing clients work without changes)
- SDK retry is **transparent** (no API changes)
- Cleanup is **non-breaking** (only deletes truly orphaned documents)

---

## Metrics and Monitoring

### Metrics to Track

1. **Idempotency:**
   - `idempotency_hits` - Duplicate requests prevented
   - `idempotency_key_age` - Age of cached keys

2. **Retries:**
   - `sdk_retry_attempts` - Number of retry attempts per operation
   - `sdk_retry_success` - Retries that eventually succeeded
   - `sdk_retry_exhausted` - Operations that failed after all retries

3. **Cleanup:**
   - `cleanup_orphaned_documents` - Documents deleted per cleanup run
   - `cleanup_duration_seconds` - Time taken per cleanup cycle

### Logging

- Log all idempotency key hits (INFO level)
- Log all retry attempts with backoff delays (WARNING level)
- Log cleanup runs with counts (INFO level)
- Log errors prominently (ERROR level)

---

## Rollout Plan

### Phase 1: Idempotency Keys (Week 1)
1. Add database migration
2. Implement idempotency repository
3. Update Raft state machine to check keys
4. Update API endpoints to accept keys
5. Test thoroughly

### Phase 2: SDK Retry Scope (Week 1)
1. Implement retry logic in SDK
2. Add configuration options
3. Update Temporal activities to use new SDK
4. Test with chaos engineering

### Phase 3: Cleanup Service (Week 2)
1. Implement cleanup service
2. Add background task
3. Add admin API endpoint
4. Monitor in production

### Phase 4: Monitoring & Tuning (Ongoing)
1. Add metrics
2. Monitor retry rates
3. Tune retry parameters
4. Optimize cleanup frequency
