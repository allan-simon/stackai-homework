"""VectorDB Python SDK.

A Python client library for interacting with the VectorDB REST API.
Provides a simple, type-safe interface for managing libraries, documents,
chunks, and performing vector similarity searches.

Example:
    from vectordb_sdk import VectorDBClient

    # Initialize client
    client = VectorDBClient(base_url="http://localhost:8000")

    # Create a library
    library = await client.create_library(
        name="my-library",
        description="My vector library",
        vector_dimension=1024
    )

    # Search
    results = await client.search(
        library_id=library.library_id,
        query_vector=[0.1, 0.2, ...],
        k=10
    )
"""

from .version import __version__
from .client import VectorDBClient
from .exceptions import (
    VectorDBError,
    VectorDBConnectionError,
    VectorDBNotFoundError,
    VectorDBValidationError,
    VectorDBConflictError,
    VectorDBServerError,
)

__all__ = [
    "VectorDBClient",
    "VectorDBError",
    "VectorDBConnectionError",
    "VectorDBNotFoundError",
    "VectorDBValidationError",
    "VectorDBConflictError",
    "VectorDBServerError",
    "__version__",
]
