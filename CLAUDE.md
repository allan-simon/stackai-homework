# Development Notes

General development practices and testing guidelines.

---

## Development Workflow

1. Make code changes
2. Run tests locally - they should pass before pushing
3. Commit and push
4. CI validates everything

**Key principle:** Test locally first, use CI for final validation.

---

## Problem Solving

When stuck or unsure:

1. **Search first** - Most problems are already solved
   - "python asyncio best practices"
   - "raft consensus edge cases"
   - "pytest async fixtures"

2. **Check if it's a known issue**
   - GitHub issues for libraries you're using
   - Stack Overflow for error messages
   - Blog posts from people who solved similar problems

3. **Look for best practices**
   - Official docs (FastAPI, pytest, asyncio)
   - Blog posts from experienced developers
   - Production code (etcd, FAISS) for reference

4. **Debugging cache issues**
   - If you suspect caching, prove it with evidence
   - Change a marker in logs/output to verify cache invalidation
   - Example: add timestamp, change response text, bump version number
   - Don't guess - demonstrate the cache is stale

Don't reinvent wheels. Use web search liberally.

---

## Testing

```bash
# Run specific test
pytest tests/integration/test_raft_election_lock_bug.py -v

# Run all tests
pytest

# With coverage
pytest --cov=vectordb tests/
```

---

## Mock Patching Guidelines

When writing tests with mocks:

**Golden Rule: Patch where the name is USED, not where it's DEFINED**

```python
# In production code (raft_node.py):
from vectordb.clustering.raft_rpc import RaftRPCClient

# In test - patch where it's USED:
patch("vectordb.clustering.raft_node.RaftRPCClient")  # ✅ Correct
patch("vectordb.clustering.raft_rpc.RaftRPCClient")   # ❌ Wrong
```

**Why?**
- Module-level imports bind the name when the module loads
- Patching the source doesn't affect already-imported names
- Must patch in the namespace where it's used

**Prefer module-level imports:**
- Better performance (import once, not per call)
- Clearer dependencies (all imports at top)
- Standard Python convention

---

## Code Style

- Type hints throughout (validated with mypy)
- Async/await for I/O operations
- Early returns for clarity
- Docstrings for public APIs
- SOLID principles

**Guiding principle:**
> "Perfection is achieved, not when there is nothing more to add, but when there is nothing left to take away."
> — Antoine de Saint-Exupéry

Keep code simple. Avoid over-engineering.

**Formatters:**
- Black for code formatting
- Ruff for linting
- Pre-commit hooks enforce these

---

## Project Structure

```
src/vectordb/
├── api/           # FastAPI endpoints
├── clustering/    # Raft consensus
├── concurrency/   # Thread safety (RW locks)
├── domain/        # Models, exceptions
├── indexing/      # Vector algorithms
├── repositories/  # Data access
├── resilience/    # Recovery, health checks
├── services/      # Business logic
├── storage/       # Database layer
└── workflows/     # Temporal workflows
```

Follow DDD principles:
- API → Services → Repositories → Domain
- Services contain business logic, not endpoints
- Repositories abstract persistence

---

## Common Patterns

### Service Layer
```python
class DocumentService:
    def __init__(self, doc_repo: DocumentRepository):
        self.doc_repo = doc_repo

    async def create_document(self, library_id: str, doc: DocumentCreate):
        # Business logic here
        return await self.doc_repo.create(...)
```

### Repository Pattern
```python
class DocumentRepository(ABC):
    @abstractmethod
    async def create(self, doc: Document) -> Document:
        pass
```

### Dependency Injection
```python
def get_service(repo: Annotated[Repo, Depends(get_repo)]) -> Service:
    return Service(repo)

@router.post("/")
async def endpoint(service: Annotated[Service, Depends(get_service)]):
    return await service.do_something()
```

---

## Testing Best Practices

**Prefer behavior over mocks:**
```python
# Not: mock_repo.create.assert_called_once()
# Instead: doc = await repo.get(doc_id); assert doc.name == expected
```

**Use in-memory repositories for tests:**
- Clearer failure messages
- Tests survive refactoring
- Actually test behavior

**Event-based synchronization:**
```python
# Not: await asyncio.sleep(0.1)
# Instead: await node.wait_for_commit(index)
```

---

## Async Guidelines

- All I/O should be async (database, network, file)
- CPU-bound work can be sync (numpy operations)
- Use `asyncio.gather()` for concurrent operations
- Avoid blocking calls in async functions

**CRITICAL: Use asyncio primitives, not threading primitives**

```python
# Good - asyncio.Lock yields control to event loop
async def good():
    lock = asyncio.Lock()
    async with lock:
        await do_work()

# Bad - threading.Lock blocks the entire event loop
async def bad():
    lock = threading.Lock()  # ❌ Blocks event loop!
    with lock:
        await do_work()

# Good - async operations
async def fetch_data():
    async with session.get(url) as resp:
        return await resp.json()

# Bad - blocking in async
async def bad():
    time.sleep(1)  # ❌ Blocks event loop!
```

**Why this matters in FastAPI:**
- FastAPI runs async code on a single-threaded event loop
- `threading.Lock` blocks the OS thread, freezing the entire application
- `asyncio.Lock` yields control back to the event loop when waiting
- All concurrent requests share the same thread - don't block it!

---

## Git Workflow

- Small, focused commits
- Descriptive commit messages
- Run tests before pushing
- Use pre-commit hooks

**Commit message format:**
```
Brief description (50 chars)

- More detailed explanation if needed
- What changed and why
```
