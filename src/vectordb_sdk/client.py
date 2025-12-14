"""VectorDB Python SDK Client.

A comprehensive, type-safe client for interacting with the VectorDB REST API.
"""

from typing import Any, NoReturn

import httpx

from .exceptions import (
    VectorDBConnectionError,
    VectorDBConflictError,
    VectorDBError,
    VectorDBNotFoundError,
    VectorDBServerError,
    VectorDBValidationError,
)


class VectorDBClient:
    """Async HTTP client for VectorDB REST API.

    This client provides a Pythonic interface for all VectorDB operations including
    library management, document/chunk CRUD, and vector similarity search.

    Args:
        base_url: Base URL of the VectorDB API (e.g., "http://localhost:8000")
        api_key: Optional API key for authentication (if enabled)
        timeout: Request timeout in seconds (default: 30)

    Example:
        async with VectorDBClient("http://localhost:8000") as client:
            library = await client.create_library(
                name="my-library",
                description="Test library",
                vector_dimension=768
            )

            results = await client.search(
                library_id=library["library_id"],
                query_vector=[0.1] * 768,
                k=10
            )
    """

    def __init__(self, base_url: str, api_key: str | None = None, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "VectorDBClient":
        """Async context manager entry."""
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=self.timeout,
        )
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        if self._client:
            await self._client.aclose()

    async def close(self) -> None:
        """Explicitly close the client."""
        if self._client:
            await self._client.aclose()

    def _handle_error(self, response: httpx.Response) -> NoReturn:
        """Convert HTTP errors to SDK exceptions."""
        try:
            error_detail = response.json().get("detail", response.text)
        except Exception:
            error_detail = response.text

        if response.status_code == 404:
            raise VectorDBNotFoundError(error_detail)
        elif response.status_code == 422:
            raise VectorDBValidationError(error_detail)
        elif response.status_code == 409:
            raise VectorDBConflictError(error_detail)
        elif 500 <= response.status_code < 600:
            raise VectorDBServerError(error_detail, status_code=response.status_code)
        else:
            raise VectorDBError(error_detail, status_code=response.status_code)

    # ============================================================================
    # Library Operations
    # ============================================================================

    async def create_library(
        self,
        name: str,
        description: str,
        vector_dimension: int,
        index_type: str = "flat",
        index_config: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new vector library.

        Args:
            name: Library name
            description: Library description
            vector_dimension: Vector dimensionality (e.g., 384, 768, 1536)
            index_type: Index type - "flat", "ivf", or "hnsw" (default: "flat")
            index_config: Index-specific configuration (e.g., {"M": 16, "ef": 200})
            metadata: Additional metadata

        Returns:
            Library response with library_id, counts, and timestamps

        Raises:
            VectorDBValidationError: If validation fails
            VectorDBConflictError: If library with name already exists
            VectorDBConnectionError: If unable to connect to server
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload = {
            "name": name,
            "description": description,
            "vector_dimension": vector_dimension,
            "index_type": index_type,
            "index_config": index_config or {},
            "metadata": metadata or {},
        }

        try:
            response = await self._client.post("/api/v1/libraries", json=payload)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def get_library(self, library_id: str) -> dict[str, Any]:
        """Get library by ID.

        Args:
            library_id: Library ID (UUIDv7 format)

        Returns:
            Library response with all details

        Raises:
            VectorDBNotFoundError: If library not found
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get(f"/api/v1/libraries/{library_id}")
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_libraries(self) -> list[dict[str, Any]]:
        """List all libraries.

        Returns:
            List of library responses
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get("/api/v1/libraries")
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def update_library(
        self,
        library_id: str,
        name: str | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Update library (partial update).

        Args:
            library_id: Library ID
            name: New library name (optional)
            description: New description (optional)
            metadata: New metadata (optional)

        Returns:
            Updated library response
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if metadata is not None:
            payload["metadata"] = metadata

        try:
            response = await self._client.put(f"/api/v1/libraries/{library_id}", json=payload)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def delete_library(self, library_id: str) -> None:
        """Delete library and all associated documents/chunks.

        Args:
            library_id: Library ID

        Raises:
            VectorDBNotFoundError: If library not found
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.delete(f"/api/v1/libraries/{library_id}")
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    # ============================================================================
    # Document Operations
    # ============================================================================

    async def create_document(
        self,
        library_id: str,
        title: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new document in a library.

        Args:
            library_id: Library ID
            title: Document title
            content: Full document content
            metadata: Additional metadata

        Returns:
            Document response with document_id and timestamps
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload = {
            "library_id": library_id,
            "title": title,
            "content": content,
            "metadata": metadata or {},
        }

        try:
            response = await self._client.post("/api/v1/documents", json=payload)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def get_document(self, document_id: str) -> dict[str, Any]:
        """Get document by ID.

        Args:
            document_id: Document ID

        Returns:
            Document response
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get(f"/api/v1/documents/{document_id}")
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_documents(self, library_id: str) -> list[dict[str, Any]]:
        """List all documents in a library.

        Args:
            library_id: Library ID

        Returns:
            List of document responses
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get(
                "/api/v1/documents", params={"library_id": library_id}
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def update_document(
        self,
        document_id: str,
        title: str | None = None,
        content: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Update document (partial update).

        Args:
            document_id: Document ID
            title: New title (optional)
            content: New content (optional)
            metadata: New metadata (optional)

        Returns:
            Updated document response
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if content is not None:
            payload["content"] = content
        if metadata is not None:
            payload["metadata"] = metadata

        try:
            response = await self._client.put(f"/api/v1/documents/{document_id}", json=payload)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def delete_document(self, document_id: str) -> None:
        """Delete document and all associated chunks.

        Args:
            document_id: Document ID
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.delete(f"/api/v1/documents/{document_id}")
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    # ============================================================================
    # Chunk Operations
    # ============================================================================

    async def create_chunk(
        self,
        document_id: str,
        library_id: str,
        content: str,
        vector: list[float],
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new chunk in a document.

        Args:
            document_id: Document ID
            library_id: Library ID
            content: Text content of the chunk
            vector: Embedding vector
            metadata: Additional metadata

        Returns:
            Chunk response with chunk_id and timestamps
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload = {
            "document_id": document_id,
            "library_id": library_id,
            "content": content,
            "vector": vector,
            "metadata": metadata or {},
        }

        try:
            response = await self._client.post("/api/v1/chunks", json=payload)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def get_chunk(self, chunk_id: str) -> dict[str, Any]:
        """Get chunk by ID.

        Args:
            chunk_id: Chunk ID

        Returns:
            Chunk response including vector
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get(f"/api/v1/chunks/{chunk_id}")
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_chunks(self, document_id: str) -> list[dict[str, Any]]:
        """List all chunks in a document.

        Args:
            document_id: Document ID

        Returns:
            List of chunk responses
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.get("/api/v1/chunks", params={"document_id": document_id})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def delete_chunk(self, chunk_id: str) -> None:
        """Delete a chunk.

        Args:
            chunk_id: Chunk ID
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        try:
            response = await self._client.delete(f"/api/v1/chunks/{chunk_id}")
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    # ============================================================================
    # Search Operations
    # ============================================================================

    async def search(
        self,
        library_id: str,
        query_vector: list[float],
        k: int = 10,
        filters: dict[str, Any] | None = None,
        include_vectors: bool = False,
    ) -> dict[str, Any]:
        """Perform k-NN similarity search.

        Args:
            library_id: Library ID to search
            query_vector: Query embedding vector
            k: Number of results to return (default: 10, max: 1000)
            filters: Optional metadata filters
            include_vectors: Whether to include vectors in response (default: False)

        Returns:
            Search response with results, total count, and query dimension

        Example:
            results = await client.search(
                library_id="019383e4-a7f2-7000-8000-123456789abc",
                query_vector=[0.1] * 768,
                k=10,
                filters={"author": "John Doe"},
                include_vectors=False
            )

            for result in results["results"]:
                print(f"Score: {result['score']}, Content: {result['content']}")
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload = {
            "query_vector": query_vector,
            "k": k,
            "filters": filters or {},
            "include_vectors": include_vectors,
        }

        try:
            response = await self._client.post(
                f"/api/v1/libraries/{library_id}/search", json=payload
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")
