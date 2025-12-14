# VectorDB Python SDK

A comprehensive, type-safe Python client library for interacting with the VectorDB REST API.

## Features

- ✅ **Fully typed** - Complete type hints for IDE autocomplete and type checking
- ✅ **Async/await** - Built on httpx for high-performance async operations
- ✅ **Context manager** - Automatic connection management
- ✅ **Comprehensive error handling** - Custom exceptions for different error types
- ✅ **Easy to use** - Pythonic interface for all VectorDB operations
- ✅ **Well documented** - Extensive docstrings and examples

## Installation

```bash
# Install from source (when in development)
pip install -e .

# Or install httpx directly if using SDK standalone
pip install httpx
```

## Quick Start

```python
import asyncio
from vectordb_sdk import VectorDBClient


async def main():
    # Initialize client with context manager
    async with VectorDBClient(base_url="http://localhost:8000") as client:
        # Create a library
        library = await client.create_library(
            name="my-library",
            description="My vector library",
            vector_dimension=768,
            index_type="flat"
        )

        # Create a document
        document = await client.create_document(
            library_id=library["library_id"],
            title="Sample Document",
            content="This is a sample document.",
        )

        # Create a chunk with embedding
        chunk = await client.create_chunk(
            document_id=document["document_id"],
            library_id=library["library_id"],
            content="Sample chunk content",
            vector=[0.1] * 768,  # Your embedding here
        )

        # Search for similar vectors
        results = await client.search(
            library_id=library["library_id"],
            query_vector=[0.2] * 768,  # Your query embedding
            k=10,
        )

        for result in results["results"]:
            print(f"Score: {result['score']:.4f}")
            print(f"Content: {result['content']}")


if __name__ == "__main__":
    asyncio.run(main())
```

## API Reference

### Client Initialization

```python
from vectordb_sdk import VectorDBClient

# Basic initialization
client = VectorDBClient(base_url="http://localhost:8000")

# With API key (if authentication is enabled)
client = VectorDBClient(
    base_url="http://localhost:8000",
    api_key="your-api-key",
    timeout=30.0
)

# Use with context manager (recommended)
async with VectorDBClient(base_url="http://localhost:8000") as client:
    # Your code here
    pass
```

### Library Operations

#### Create Library

```python
library = await client.create_library(
    name="my-library",
    description="My vector library",
    vector_dimension=768,
    index_type="flat",  # Options: flat, ivf, hnsw
    index_config={"nlist": 100},  # Index-specific config
    metadata={"key": "value"}  # Custom metadata
)
```

#### Get Library

```python
library = await client.get_library(library_id="019383e4-a7f2-7000-8000-123456789abc")
```

#### List Libraries

```python
libraries = await client.list_libraries()
for lib in libraries:
    print(f"{lib['name']}: {lib['chunk_count']} chunks")
```

#### Update Library

```python
updated = await client.update_library(
    library_id="019383e4-a7f2-7000-8000-123456789abc",
    name="new-name",
    description="Updated description",
    metadata={"updated": True}
)
```

#### Delete Library

```python
# Cascade deletes all documents and chunks
await client.delete_library(library_id="019383e4-a7f2-7000-8000-123456789abc")
```

### Document Operations

#### Create Document

```python
document = await client.create_document(
    library_id="019383e4-a7f2-7000-8000-123456789abc",
    title="My Document",
    content="Full document content...",
    metadata={
        "author": "John Doe",
        "category": "technical",
        "tags": ["python", "tutorial"]
    }
)
```

#### Get Document

```python
document = await client.get_document(document_id="019383e5-b8c3-7000-8000-abcdef123456")
```

#### List Documents

```python
documents = await client.list_documents(library_id="019383e4-a7f2-7000-8000-123456789abc")
```

#### Update Document

```python
updated = await client.update_document(
    document_id="019383e5-b8c3-7000-8000-abcdef123456",
    title="Updated Title",
    metadata={"version": 2}
)
```

#### Delete Document

```python
# Cascade deletes all chunks
await client.delete_document(document_id="019383e5-b8c3-7000-8000-abcdef123456")
```

### Chunk Operations

#### Create Chunk

```python
chunk = await client.create_chunk(
    document_id="019383e5-b8c3-7000-8000-abcdef123456",
    library_id="019383e4-a7f2-7000-8000-123456789abc",
    content="Chunk text content",
    vector=[0.1, 0.2, 0.3, ...],  # Embedding vector
    metadata={
        "chunk_index": 0,
        "section": "introduction",
        "token_count": 150
    }
)
```

#### Get Chunk

```python
chunk = await client.get_chunk(chunk_id="019383e6-c9d4-7000-8000-111111111111")
```

#### List Chunks

```python
chunks = await client.list_chunks(document_id="019383e5-b8c3-7000-8000-abcdef123456")
```

#### Delete Chunk

```python
await client.delete_chunk(chunk_id="019383e6-c9d4-7000-8000-111111111111")
```

### Search Operations

#### Basic Search

```python
results = await client.search(
    library_id="019383e4-a7f2-7000-8000-123456789abc",
    query_vector=[0.1, 0.2, 0.3, ...],  # Your query embedding
    k=10,  # Number of results
)

# Access results
for result in results["results"]:
    print(f"Score: {result['score']:.4f}")
    print(f"Content: {result['content']}")
    print(f"Chunk ID: {result['chunk_id']}")
    print(f"Metadata: {result['metadata']}")
```

#### Search with Filters

```python
results = await client.search(
    library_id="019383e4-a7f2-7000-8000-123456789abc",
    query_vector=[0.1] * 768,
    k=10,
    filters={
        "author": "John Doe",
        "category": "technical",
        "language": "en"
    },
    include_vectors=False  # Exclude vectors from response (smaller payload)
)
```

## Error Handling

The SDK provides custom exceptions for different error types:

```python
from vectordb_sdk import (
    VectorDBError,              # Base exception
    VectorDBConnectionError,    # Connection failures
    VectorDBNotFoundError,      # 404 errors
    VectorDBValidationError,    # 422 validation errors
    VectorDBConflictError,      # 409 conflicts
    VectorDBServerError,        # 5xx server errors
)

try:
    library = await client.get_library("invalid-id")
except VectorDBNotFoundError as e:
    print(f"Library not found: {e.message}")
except VectorDBConnectionError as e:
    print(f"Connection failed: {e.message}")
except VectorDBError as e:
    print(f"General error: {e.message} (status: {e.status_code})")
```

## Examples

### Complete Workflow Example

See `examples/sdk_usage.py` for a comprehensive example demonstrating:
- Library creation and management
- Document and chunk operations
- Vector similarity search
- Error handling
- Resource cleanup

```bash
python examples/sdk_usage.py
```

### Basic Example

See `examples/sdk_basic_example.py` for a minimal quick-start example:

```bash
python examples/sdk_basic_example.py
```

## Integration with Embedding APIs

### Using Cohere Embeddings

```python
import cohere
from vectordb_sdk import VectorDBClient

co = cohere.Client("your-cohere-api-key")

async with VectorDBClient(base_url="http://localhost:8000") as client:
    # Create library
    library = await client.create_library(
        name="cohere-library",
        description="Using Cohere embeddings",
        vector_dimension=384,  # embed-english-light-v3.0
    )

    # Generate embedding
    text = "Sample text to embed"
    response = co.embed(
        texts=[text],
        model="embed-english-light-v3.0"
    )
    vector = response.embeddings[0]

    # Create chunk with embedding
    chunk = await client.create_chunk(
        document_id=document_id,
        library_id=library["library_id"],
        content=text,
        vector=vector,
    )

    # Search with query embedding
    query = "search query"
    query_response = co.embed(texts=[query], model="embed-english-light-v3.0")
    query_vector = query_response.embeddings[0]

    results = await client.search(
        library_id=library["library_id"],
        query_vector=query_vector,
        k=10,
    )
```

## Testing

Run integration tests (requires running VectorDB server):

```bash
# Start VectorDB server first
docker-compose up -d

# Run SDK tests
pytest tests/integration/test_sdk.py -v

# Run with coverage
pytest tests/integration/test_sdk.py --cov=vectordb_sdk --cov-report=html
```

## Type Checking

The SDK is fully typed and can be checked with mypy:

```bash
mypy src/vectordb_sdk/
```

## Best Practices

### 1. Use Context Manager

Always use the async context manager to ensure proper cleanup:

```python
async with VectorDBClient(base_url="http://localhost:8000") as client:
    # Your code here
    pass
```

### 2. Handle Errors Gracefully

Use specific exception types for better error handling:

```python
from vectordb_sdk import VectorDBNotFoundError, VectorDBValidationError

try:
    library = await client.get_library(library_id)
except VectorDBNotFoundError:
    # Handle not found
    library = await client.create_library(...)
except VectorDBValidationError as e:
    # Handle validation error
    print(f"Invalid input: {e.message}")
```

### 3. Batch Operations

For bulk operations, reuse the same client instance:

```python
async with VectorDBClient(base_url="http://localhost:8000") as client:
    # Create multiple chunks efficiently
    for text, vector in zip(texts, vectors):
        await client.create_chunk(
            document_id=document_id,
            library_id=library_id,
            content=text,
            vector=vector,
        )
```

### 4. Optimize Search Responses

Use `include_vectors=False` when you don't need vectors in search results:

```python
results = await client.search(
    library_id=library_id,
    query_vector=query_vector,
    k=10,
    include_vectors=False  # Smaller response payload
)
```

## Contributing

Contributions are welcome! Please ensure:
- Code is fully typed with type hints
- All tests pass
- New features include tests and documentation
- Code follows black formatting (line length 100)

## License

This SDK is part of the VectorDB project. See main project README for license information.
