# Claude Development Notes

## Core Rules

1. ❌ **DON'T touch `/vagrant` directory** - that's a different workspace
2. ✅ **DO use your own workspace:** `/home/vagrant/workspace/homework-stackai-*`
3. ✅ **DO set up your environment** from your workspace
4. ✅ **DO test locally** before creating a PR

## Workspace Setup

You'll be working in a workspace directory like:
```
/home/vagrant/workspace/homework-stackai-XXXXXXXX
```

**First thing to do:** Fix the Python environment to use YOUR workspace, not `/vagrant`

### Check Current Setup

```bash
$ python -c "import vectordb; print(vectordb.__file__)"
/vagrant/src/vectordb/...  # ❌ Wrong! Using /vagrant
```

### Fix It

Reinstall the package from YOUR workspace using `uv`:
```bash
uv pip install -e /home/vagrant/workspace/homework-stackai-XXXXXXXX
# Or simply (from your workspace directory):
uv pip install -e .
```

### Verify It Worked

```bash
$ python -c "import vectordb; print(vectordb.__file__)"
/home/vagrant/workspace/homework-stackai-XXXXXXXX/src/vectordb/...  # ✅ Correct!
```

## Development Workflow

1. **First time:** Fix Python environment (see above)
2. Make your code changes
3. **Run tests locally** - they should pass!
   ```bash
   pytest tests/integration/test_raft_election_lock_bug.py -v
   ```
4. Commit your changes
5. Push to GitHub
6. Create PR
7. CI runs full test suite as final validation

## Why This Matters

- `/vagrant` is a separate workspace on a different branch
- If Python imports from `/vagrant`, you're testing old code
- You need to test YOUR changes before pushing
- CI is for final validation, not primary testing

## Testing

Run tests locally to verify your changes:

```bash
# Run specific test file
pytest tests/integration/test_raft_election_lock_bug.py -v

# Run all tests
pytest

# Run with coverage
pytest --cov=vectordb tests/
```

If imports are still coming from `/vagrant`, you forgot step 1 (reinstall package).

## Mock Patching with Module-Level Imports

When writing tests that mock imports:

**Golden Rule: Patch where the name is USED, not where it's DEFINED**

```python
# In production code (raft_node.py):
from vectordb.clustering.raft_rpc import RaftRPCClient  # Module-level import

# In test - patch where it's USED:
patch("vectordb.clustering.raft_node.RaftRPCClient")  # ✅ Correct
patch("vectordb.clustering.raft_rpc.RaftRPCClient")   # ❌ Won't work
```

**Why?**
- With module-level imports, the name is bound when the module loads
- Patching the source won't affect already-imported names
- Must patch in the namespace where it's used

**With local imports (inside functions):**
```python
# In production code:
def foo():
    from some_module import SomeClass  # Local import at runtime

# In test:
patch("some_module.SomeClass")  # ✅ Works (import happens at call time)
```

**However:** Prefer module-level imports for:
- Better performance (import once, not per call)
- Clearer dependencies (all imports at top)
- Standard Python convention
