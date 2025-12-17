# Ingestion Fault Tolerance - Design

Three improvements to make ingestion retry-safe and fault-tolerant.

---

## 1. Idempotency Keys

**Problem:** Retrying failed requests creates duplicates.

**Solution:** Client provides `Idempotency-Key` header. Server stores key after successful operation.

### Schema
New table `idempotency_keys` with:
- Primary key: `idempotency_key`
- Fields: `operation_type`, `resource_id`, `created_at`, `expires_at` (24h TTL)
- Indexes: on `expires_at` (cleanup), on `(operation_type, resource_id)` (lookups)

### API
```
POST /libraries/{id}/documents
Idempotency-Key: ing_abc123

→ 201 Created (new) or 200 OK (duplicate)
```

### Implementation
- Check in Raft state machine (after commit, on all nodes)
- Return existing resource if key exists
- Store key after successful creation
- Periodic cleanup of expired keys (>24h)

### SDK
- Auto-generate UUID v4 with `ing_` prefix if not provided
- Retry with same key on 5xx/timeout

---

## 2. Extended SDK Retry Scope

**Problem:** SDK only retries network errors, not server errors.

**Current retry:** Connection errors, DNS failures
**New retry:** 5xx (500, 502, 503, 504), timeouts

### Retry Policy
- Max 3 attempts
- Exponential backoff: 1s, 2s, 4s
- Retry on: 5xx, network errors, timeouts
- Don't retry: 4xx (except 429), auth errors
- Rate limit (429): exponential backoff, respect `Retry-After` header

---

## 3. Orphaned Document Cleanup

**Problem:** Failed ingestion leaves documents without chunks.

**Root causes:**
1. Temporal workflow fails after creating document
2. Leader failure during chunk creation
3. Client timeout during upload

### Detection
Query for documents with no chunks, older than 1 hour:
```sql
SELECT d.* FROM documents d
LEFT JOIN chunks c ON c.document_id = d.document_id
WHERE c.chunk_id IS NULL AND d.created_at < datetime('now', '-1 hour');
```

### Cleanup Service
- Temporal workflow runs every 6 hours
- Activities: `find_orphaned_documents`, `delete_document`
- Logs cleanup actions for audit trail

### Safety
- Only delete if created >1h ago (avoid race with active ingestion)
- Transaction: check + delete atomically
- Metrics: track cleanup count, failures

---

## Implementation Plan

### Phase 1: Idempotency Keys
- [x] Database migration
- [x] Repository layer
- [x] Raft state machine integration
- [x] API endpoints accept header
- [ ] SDK auto-generates keys
- [ ] Integration tests
- [ ] Cleanup service

### Phase 2: Extended Retry Scope
- [ ] Update SDK retry decorator
- [ ] Add 5xx error handling
- [ ] Rate limit (429) handling
- [ ] Integration tests

### Phase 3: Orphaned Document Cleanup
- [ ] Temporal workflow
- [ ] Activities implementation
- [ ] Schedule: every 6 hours
- [ ] Metrics and logging
- [ ] Integration tests

---

## Testing Strategy

### Unit Tests
- Idempotency key validation and TTL
- Retry logic with different error types
- Orphaned document detection query

### Integration Tests
- Duplicate operation with same key returns 200
- Different keys create new resources
- SDK retries 5xx with exponential backoff
- Cleanup workflow deletes orphans

### Chaos Tests
- Leader failure during chunk creation → cleanup removes orphan
- Network partition during ingestion → retry succeeds
- Rate limit → SDK backs off and retries

---

## Metrics

Prometheus metrics to track:

**Idempotency:**
- `idempotency_key_hit_total` - Duplicates detected
- `idempotency_key_miss_total` - New operations
- `idempotency_key_expired_total` - Keys cleaned up

**Retries:**
- `sdk_retry_attempt_total{error_type}` - Retry attempts by error
- `sdk_retry_success_total` - Successful retries
- `sdk_retry_exhausted_total` - Failed after max retries

**Cleanup:**
- `orphaned_documents_found_total` - Documents found
- `orphaned_documents_deleted_total` - Documents deleted
- `cleanup_run_duration_seconds` - Cleanup duration

---

## Rollout Plan

1. **Week 1:** Idempotency keys (backward compatible)
2. **Week 2:** SDK with auto-generated keys
3. **Week 3:** Extended retry scope
4. **Week 4:** Orphaned document cleanup (dry-run first)

---

## FAQ

**Q: Why 24h TTL for idempotency keys?**
A: Balance safety (retries complete within hours) and storage (cleanup old keys).

**Q: What if client retries with different key?**
A: Creates duplicate. Document-level deduplication by title can help.

**Q: Why check idempotency in state machine, not API?**
A: Raft replicates to all nodes. Check must happen after commit on all nodes.

**Q: Why 1 hour delay for orphan cleanup?**
A: Avoid race with slow/retried ingestion workflows.

**Q: What about in-progress ingestions?**
A: Temporal tracks workflow state. Cleanup only targets documents with no chunks.
