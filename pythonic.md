# Modern Python Features Guide (3.9 - 3.14)

A reference guide for modern Python features we should leverage in this codebase.

## ✅ Currently Using

- ✅ **Built-in generic types** (3.9+): `dict[str, Any]`, `list[float]`
- ✅ **Union operator** (3.10+): `dict[str, Any] | None`
- ✅ **Native uuid7** (3.13+): `from uuid import uuid7`

## 🔍 Features to Consider

### Python 3.9 (October 2019)

#### PEP 584: Dictionary Merge & Update Operators
```python
# Old way
config = {**defaults, **user_config}

# New way (more readable)
config = defaults | user_config

# In-place update
config |= user_overrides
```

**Use case in our code:**
- Merging `index_config` with defaults
- Combining metadata dictionaries

#### PEP 616: String Methods (removeprefix/removesuffix)
```python
# Old way
if filename.endswith('.json'):
    name = filename[:-5]

# New way
name = filename.removesuffix('.json')
```

**Use case in our code:**
- File path handling
- String processing in document/chunk content

---

### Python 3.10 (October 2021)

#### PEP 634: Structural Pattern Matching (match/case)
```python
# Old way
if index_type == "flat":
    return FlatIndex()
elif index_type == "ivf":
    return IVFIndex()
elif index_type == "hnsw":
    return HNSWIndex()
else:
    raise ValueError(f"Unknown index type: {index_type}")

# New way (more expressive)
match index_type:
    case "flat":
        return FlatIndex()
    case "ivf":
        return IVFIndex()
    case "hnsw":
        return HNSWIndex()
    case _:
        raise ValueError(f"Unknown index type: {index_type}")
```

**Use case in our code:**
- Index type selection in `index_factory.py`
- Request routing in API endpoints
- Error handling based on exception types

#### PEP 604: Union Types with `|`
✅ **Already using**: `dict[str, Any] | None`

---

### Python 3.11 (October 2022)

#### PEP 673: Self Type
```python
from typing import Self  # Python 3.11+

class Library:
    @classmethod
    def create(cls, name: str) -> Self:  # Better than "Library"
        return cls(...)

    def with_name(self, name: str) -> Self:  # Return same type
        self.name = name
        return self
```

**Use case in our code:**
- All `.create()` factory methods
- Fluent interface methods (method chaining)
- Builder patterns

#### PEP 675: Literal String Type
```python
from typing import LiteralString

def execute_sql(query: LiteralString) -> None:
    # Only accepts literal strings, prevents SQL injection
    ...

# OK
execute_sql("SELECT * FROM users WHERE id = ?")

# Error: f-strings not allowed (prevents injection)
execute_sql(f"SELECT * FROM users WHERE name = {user_input}")
```

**Use case in our code:**
- SQL query construction in repositories
- Security-critical string operations

#### PEP 681: @dataclass_transform
Already using dataclasses, but useful for custom decorators.

#### Exception Groups (PEP 654)
```python
# Handle multiple exceptions at once
try:
    # Batch operations
    results = await asyncio.gather(*tasks, return_exceptions=True)
except* ValueError as eg:
    # Handle all ValueErrors
    for exc in eg.exceptions:
        log.error(f"Value error: {exc}")
except* ConnectionError as eg:
    # Handle all ConnectionErrors separately
    for exc in eg.exceptions:
        log.error(f"Connection error: {exc}")
```

**Use case in our code:**
- Batch document processing
- Parallel search across multiple indexes
- Temporal workflow error handling

---

### Python 3.12 (October 2023)

#### PEP 695: Type Parameter Syntax
```python
# Old way
from typing import Generic, TypeVar
T = TypeVar('T')

class Container(Generic[T]):
    def __init__(self, value: T) -> None:
        self.value = value

# New way (cleaner)
class Container[T]:
    def __init__(self, value: T) -> None:
        self.value = value

# Generic functions
def first[T](items: list[T]) -> T:
    return items[0]

# Type aliases
type Vector = list[float]
type IndexConfig = dict[str, Any]
```

**Use case in our code:**
- Generic repository base class
- Index interface with type parameters
- Type aliases for complex types (`Vector`, `Metadata`, etc.)

#### PEP 701: F-String Improvements
```python
# Can now use quotes inside f-strings more easily
message = f"User said: {user.say('hello')}"  # Works now!

# Multi-line f-strings
query = f"""
    SELECT * FROM {table}
    WHERE {condition}
    AND status = 'active'
"""

# Nested f-strings
result = f"{f"{x:.2f}"}"  # Works now!
```

**Use case in our code:**
- Log messages with nested data
- SQL query construction
- Error messages with context

#### PEP 692: Unpack TypedDict with **kwargs
```python
from typing import TypedDict, Unpack

class SearchParams(TypedDict):
    query: list[float]
    k: int
    filters: dict[str, Any]

def search(**kwargs: Unpack[SearchParams]) -> list[dict]:
    # Type-safe kwargs unpacking
    ...

# Usage
search(query=vector, k=10, filters={})
```

**Use case in our code:**
- Search API with multiple parameters
- Index configuration
- Repository method parameters

#### PEP 698: @override Decorator
```python
from typing import override

class FlatIndex(VectorIndex):
    @override
    def search(self, query: list[float], k: int) -> list[str]:
        # Type checker ensures this actually overrides parent method
        ...
```

**Use case in our code:**
- All index implementations (FlatIndex, IVFIndex, HNSWIndex)
- Repository implementations
- Service class overrides

---

### Python 3.13 (October 2024)

#### Native uuid7 Support
✅ **Already using**: `from uuid import uuid7`

#### PEP 667: Consistent locals() Semantics
More predictable behavior for `locals()` - useful for debugging.

#### PEP 669: Low Impact Monitoring
Better performance monitoring hooks - useful for profiling.

#### Experimental JIT Compiler
Can be enabled with `PYTHON_JIT=1` for performance gains.

**Use case in our code:**
- Vector similarity computations (CPU-intensive)
- Large-scale index building

#### Better Error Messages
Even better error messages and tracebacks.

---

### Python 3.14 (Expected October 2025, Currently Alpha)

Note: Python 3.14 is still in development. Features may change.

#### Potential Features
- Further performance improvements
- Additional type system enhancements
- Standard library updates

---

## 🎯 Recommended Action Items

### High Priority

1. **Use `Self` type** (3.11+)
   - Replace `-> "Library"` with `-> Self` in all factory methods
   - Location: All domain models (`library.py`, `document.py`, `chunk.py`)

2. **Use type parameter syntax** (3.12+)
   - Create type aliases: `type Vector = list[float]`
   - Generic base classes with `[T]` syntax
   - Location: `repositories/base.py`, `indexing/base.py`

3. **Use `@override` decorator** (3.12+)
   - Mark all overridden methods in index implementations
   - Location: `indexing/flat_index.py`, `ivf_index.py`, `hnsw_index.py`

4. **Use pattern matching** (3.10+)
   - Replace if/elif chains in index factory
   - Location: `indexing/index_factory.py`, API routing

### Medium Priority

5. **Use dictionary merge operators** (3.9+)
   - Simplify config merging: `config = defaults | user_config`
   - Location: Service classes, configuration handling

6. **Use `LiteralString`** (3.11+)
   - Secure SQL query construction
   - Location: `storage/sqlite_manager.py`, repositories

7. **Use Exception Groups** (3.11+)
   - Batch operation error handling
   - Location: Temporal workflows, batch processing

### Low Priority

8. **Use string prefix/suffix methods** (3.9+)
   - Cleaner string operations where applicable
   - Location: File handling, string processing

9. **Use `Unpack` for kwargs** (3.12+)
   - Type-safe search parameters
   - Location: `services/search_service.py`, API endpoints

---

## 📊 Feature Adoption Checklist

- [x] Built-in generic types (3.9+)
- [x] Union operator `|` (3.10+)
- [x] Native uuid7 (3.13+)
- [ ] Dictionary merge operator `|` (3.9+)
- [ ] Pattern matching `match/case` (3.10+)
- [ ] `Self` type (3.11+)
- [ ] `@override` decorator (3.12+)
- [ ] Type parameter syntax `[T]` (3.12+)
- [ ] `LiteralString` for SQL (3.11+)
- [ ] Exception Groups (3.11+)
- [ ] F-string improvements (3.12+)
- [ ] `Unpack` TypedDict (3.12+)

---

## 🚀 Next Steps

1. Review this document as we implement each phase
2. Apply high-priority features in upcoming code
3. Refactor existing code gradually to use modern features
4. Update this checklist as features are adopted

---

## 📚 Resources

- [What's New in Python 3.9](https://docs.python.org/3/whatsnew/3.9.html)
- [What's New in Python 3.10](https://docs.python.org/3/whatsnew/3.10.html)
- [What's New in Python 3.11](https://docs.python.org/3/whatsnew/3.11.html)
- [What's New in Python 3.12](https://docs.python.org/3/whatsnew/3.12.html)
- [What's New in Python 3.13](https://docs.python.org/3/whatsnew/3.13.html)
- [Python 3.14 Development](https://docs.python.org/3.14/whatsnew/3.14.html)
