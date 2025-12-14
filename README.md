# stackai-homework

## Python SDK

VectorDB includes a comprehensive Python SDK for easy programmatic access to the REST API.

### Installation

```bash
# Install SDK dependencies
pip install httpx

# Or install with dev dependencies
pip install -e ".[dev]"
```

### Quick Start

```python
import asyncio
from vectordb_sdk import VectorDBClient


async def main():
    async with VectorDBClient(base_url="http://localhost:8000") as client:
        # Create library
        library = await client.create_library(
            name="my-library",
            description="My vector library",
            vector_dimension=768,
        )

        # Search
        results = await client.search(
            library_id=library["library_id"],
            query_vector=[0.1] * 768,
            k=10,
        )

        print(f"Found {results['total']} results")


if __name__ == "__main__":
    asyncio.run(main())
```

### Features

- ✅ Fully typed with type hints
- ✅ Async/await support
- ✅ Context manager for automatic cleanup
- ✅ Comprehensive error handling
- ✅ Complete API coverage (libraries, documents, chunks, search)

### Examples

See comprehensive examples in the `examples/` directory:

```bash
# Full SDK demonstration
python examples/sdk_usage.py

# Basic quick-start example
python examples/sdk_basic_example.py
```

### Documentation

Full SDK documentation is available in [`src/vectordb_sdk/README.md`](src/vectordb_sdk/README.md).

### Testing

Run SDK integration tests:

```bash
# Start server first
docker-compose up -d

# Run tests
pytest tests/integration/test_sdk.py -v
```
