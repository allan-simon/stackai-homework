# Claude Development Notes

## Workspace Setup

You'll be working in a workspace directory like:
```
/home/vagrant/workspace/homework-stackai-XXXXXXXX
```

## Python Environment Issue & Fix

**Problem:** The system has a venv with an editable install pointing to `/vagrant`:
```bash
$ python -c "import vectordb; print(vectordb.__file__)"
/vagrant/src/vectordb/...  # Wrong location!
```

**Solution:** Reinstall the package from your workspace on first setup:
```bash
pip install -e /home/vagrant/workspace/homework-stackai-XXXXXXXX
```

**Verify it worked:**
```bash
$ python -c "import vectordb; print(vectordb.__file__)"
/home/vagrant/workspace/homework-stackai-XXXXXXXX/src/vectordb/...  # ✅ Correct!
```

## Development Workflow

1. **First time setup:** Run `pip install -e .` in your workspace
2. Make changes in your workspace
3. **Run tests locally** to verify your changes work
4. Commit and push to GitHub
5. CI will run the full test suite

## Testing

You should be able to run tests locally:
```bash
# Run all tests
pytest

# Run specific test
pytest tests/integration/test_raft_election_lock_bug.py -v

# Run with coverage
pytest --cov=vectordb tests/
```

If tests import from `/vagrant` instead of your workspace, you need to reinstall the package (see above).

## Mock Patching with Module-Level Imports

When writing tests that mock imports:

**Golden Rule: Patch where the name is USED, not where it's DEFINED**

```python
# In production code (raft_node.py):
from vectordb.clustering.raft_rpc import RaftRPCClient  # Module-level import

# In test:
patch("vectordb.clustering.raft_node.RaftRPCClient")  # ✅ Where it's USED
patch("vectordb.clustering.raft_rpc.RaftRPCClient")  # ❌ Where it's DEFINED (won't work)
```

**Why?**
- With module-level imports, the name is bound when the module loads
- Patching the source module won't affect already-imported names
- Must patch in the namespace where it's actually used

**With local imports (inside functions):**
```python
# In production code:
def foo():
    from some_module import SomeClass  # Local import

# In test:
patch("some_module.SomeClass")  # ✅ Works because import happens at runtime
```

But prefer module-level imports for:
- Better performance (import once, not per call)
- Clearer dependencies (all imports at top)
- Standard Python convention
