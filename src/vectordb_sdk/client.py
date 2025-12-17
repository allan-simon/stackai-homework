"""VectorDB Python SDK Client.

A comprehensive, type-safe client for interacting with the VectorDB REST API.
Supports Raft clusters with automatic leader discovery and failover.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, NoReturn, TypeVar

import httpx

from .exceptions import (
    VectorDBConnectionError,
    VectorDBConflictError,
    VectorDBError,
    VectorDBNotFoundError,
    VectorDBNotLeaderError,
    VectorDBServerError,
    VectorDBValidationError,
)
from .idempotency import generate_idempotency_key
from .retry import RetryConfig, retry_with_backoff

logger = logging.getLogger(__name__)

T = TypeVar("T")


class VectorDBClient:
    """Async HTTP client for VectorDB REST API with Raft cluster support.

    This client provides a Pythonic interface for all VectorDB operations including
    library management, document/chunk CRUD, and vector similarity search.

    **Raft Cluster Support:**
    When connecting to a Raft cluster, provide multiple node URLs. The SDK will
    automatically discover the leader and route write operations to it. On leader
    changes, the SDK transparently retries with the new leader.

    Args:
        base_url: Single node URL (e.g., "http://localhost:8000") OR
                 comma-separated URLs (e.g., "http://node-1:8000,http://node-2:8000") OR
                 list of node URLs for Raft cluster (e.g., ["http://node-1:8000", ...])
        api_key: Optional API key for authentication (if enabled)
        timeout: Request timeout in seconds (default: 30)
        raft_aware: Enable Raft leader discovery (default: True if multiple nodes provided)
        transport: Optional custom HTTPX transport (e.g., ASGITransport for testing)

    Examples:
        # Single node
        async with VectorDBClient("http://localhost:8000") as client:
            library = await client.create_library(...)

        # Raft cluster - comma-separated string (convenient for env vars)
        async with VectorDBClient("http://node-1:8000,http://node-2:8000,http://node-3:8000") as client:
            library = await client.create_library(...)  # Automatically uses leader

        # Raft cluster - list of URLs (programmatic)
        async with VectorDBClient([
            "http://node-1:8000",
            "http://node-2:8000",
            "http://node-3:8000"
        ]) as client:
            library = await client.create_library(...)  # Automatically uses leader
    """

    def __init__(
        self,
        base_url: str | list[str],
        api_key: str | None = None,
        timeout: float = 30.0,
        raft_aware: bool | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_config: RetryConfig | None = None,
    ):
        # Handle both single URL, comma-separated URLs, and list of nodes
        if isinstance(base_url, list):
            self.nodes = [url.rstrip("/") for url in base_url]
            self.base_url = self.nodes[0]  # Default to first node
            self.raft_aware = True if raft_aware is None else raft_aware
        elif "," in base_url:
            # Comma-separated URLs - parse and treat as cluster
            self.nodes = [url.strip().rstrip("/") for url in base_url.split(",")]
            self.base_url = self.nodes[0]  # Default to first node
            self.raft_aware = True if raft_aware is None else raft_aware
        else:
            # Single URL
            self.nodes = [base_url.rstrip("/")]
            self.base_url = base_url.rstrip("/")
            self.raft_aware = False if raft_aware is None else raft_aware

        self.api_key = api_key
        self.timeout = timeout
        self.transport = transport  # Optional custom transport (e.g., ASGITransport for testing)
        self.retry_config = retry_config or RetryConfig()  # Default retry configuration
        self._client: httpx.AsyncClient | None = None
        self._leader_url: str | None = None  # Discovered leader URL

    @property
    def client(self) -> httpx.AsyncClient:
        """Get the HTTP client, raising an error if not initialized."""
        if self._client is None:
            raise RuntimeError(
                "Client not initialized. Use 'async with VectorDBClient(...) as client:' context manager."
            )
        return self._client

    async def _discover_leader(self) -> str | None:
        """Discover the current Raft leader by querying all nodes.

        Returns:
            Leader URL if found, None otherwise
        """
        if not self.raft_aware:
            return self.base_url

        logger.debug(f"Discovering Raft leader among {len(self.nodes)} nodes")

        for node in self.nodes:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    response = await client.get(f"{node}/raft/status")
                    if response.status_code == 200:
                        status = response.json()
                        if status.get("state") == "leader":
                            logger.info(f"Discovered leader: {node}")
                            return node
            except Exception as e:
                logger.debug(f"Failed to query {node}: {e}")
                continue

        logger.warning("No leader found in Raft cluster")
        return None

    async def __aenter__(self) -> "VectorDBClient":
        """Async context manager entry with Raft leader discovery."""
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # Discover leader if in Raft mode (skip if using custom transport for testing)
        if self.raft_aware and not self.transport:
            leader = await self._discover_leader()
            if leader:
                self._leader_url = leader
                self.base_url = leader
            else:
                logger.warning("Leader not found, using first node")

        # Use custom transport if provided (e.g., ASGITransport for testing)
        if self.transport:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=self.timeout,
                transport=self.transport,
            )
        else:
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

        # Check for Raft "not the leader" error
        if isinstance(error_detail, dict) and error_detail.get("error") == "not_leader":
            # Structured error from API: {'error': 'not_leader', 'message': '...', 'current_leader': 'node-X'}
            message = error_detail.get("message", "Not the leader")
            leader_id = error_detail.get("current_leader")  # Direct field from API
            raise VectorDBNotLeaderError(message, leader_id=leader_id)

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

    async def _retry_on_leader_change(
        self, operation: Callable[[], Awaitable[T]], max_retries: int = 2
    ) -> T:
        """Retry a write operation if the leader changes.

        This wrapper automatically handles Raft leader failover:
        1. Try the operation on the current leader
        2. If NotLeaderError: rediscover leader and retry
        3. Repeat up to max_retries times

        Args:
            operation: Async callable that performs the operation
            max_retries: Maximum number of retries (default: 2)

        Returns:
            Result from the operation

        Raises:
            VectorDBNotLeaderError: If still getting leader errors after retries
            Other exceptions: Propagated from the operation
        """
        for attempt in range(max_retries + 1):
            try:
                return await operation()
            except VectorDBNotLeaderError:
                if attempt >= max_retries:
                    logger.error(f"Leader failover failed after {max_retries} retries")
                    raise

                if not self.raft_aware:
                    # Not in Raft mode, can't retry
                    raise

                logger.info(
                    f"Leader changed, rediscovering (attempt {attempt + 1}/{max_retries + 1})"
                )

                # Rediscover leader
                leader = await self._discover_leader()
                if leader and leader != self.base_url:
                    logger.info(f"Switching from {self.base_url} to new leader {leader}")
                    self.base_url = leader
                    self._leader_url = leader
                    # Update client base URL
                    if self._client:
                        await self._client.aclose()
                        headers = {}
                        if self.api_key:
                            headers["Authorization"] = f"Bearer {self.api_key}"
                        self._client = httpx.AsyncClient(
                            base_url=self.base_url,
                            headers=headers,
                            timeout=self.timeout,
                        )
                else:
                    logger.warning("Could not find new leader for retry")
                    raise

        # This should never be reached due to raises above, but satisfies mypy
        raise VectorDBError("Retry loop completed without return")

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
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a new vector library.

        Args:
            name: Library name
            description: Library description
            vector_dimension: Vector dimensionality (e.g., 384, 768, 1536)
            index_type: Index type - "flat", "ivf", or "hnsw" (default: "flat")
            index_config: Index-specific configuration (e.g., {"M": 16, "ef": 200})
            metadata: Additional metadata
            idempotency_key: Optional idempotency key (auto-generated if not provided)

        Returns:
            Library response with library_id, counts, and timestamps

        Raises:
            VectorDBValidationError: If validation fails
            VectorDBConflictError: If library with name already exists
            VectorDBConnectionError: If unable to connect to server
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        # Auto-generate idempotency key if not provided
        if idempotency_key is None:
            idempotency_key = generate_idempotency_key()

        payload = {
            "name": name,
            "description": description,
            "vector_dimension": vector_dimension,
            "index_type": index_type,
            "index_config": index_config or {},
            "metadata": metadata or {},
        }

        async def _operation() -> dict[str, Any]:
            try:
                response = await self.client.post(
                    "/api/v1/libraries",
                    json=payload,
                    headers={"Idempotency-Key": idempotency_key},
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        # Wrap with retry logic, then leader failover
        async def _with_retry() -> dict[str, Any]:
            return await retry_with_backoff(_operation, self.retry_config, idempotency_key)

        return await self._retry_on_leader_change(_with_retry)

    async def get_library(self, library_id: str) -> dict[str, Any]:
        """Get library by ID.

        Args:
            library_id: Library ID (UUIDv7 format)

        Returns:
            Library response with all details

        Raises:
            VectorDBNotFoundError: If library not found
        """
        try:
            response = await self.client.get(f"/api/v1/libraries/{library_id}")
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_libraries(self, page: int = 1) -> list[dict[str, Any]]:
        """List all libraries with pagination.

        Args:
            page: Page number (1-indexed, default: 1)

        Returns:
            List of library responses (extracts data from paginated response)
        """
        try:
            response = await self.client.get("/api/v1/libraries", params={"page": page})
            response.raise_for_status()
            paginated_result = response.json()
            # Extract data from paginated response for backwards compatibility
            result: list[dict[str, Any]] = paginated_result.get("data", [])
            return result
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

        async def _operation() -> dict[str, Any]:
            try:
                response = await self.client.put(f"/api/v1/libraries/{library_id}", json=payload)
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        return await self._retry_on_leader_change(_operation)

    async def delete_library(self, library_id: str) -> None:
        """Delete library and all associated documents/chunks.

        Args:
            library_id: Library ID

        Raises:
            VectorDBNotFoundError: If library not found
        """

        async def _operation() -> None:
            try:
                response = await self.client.delete(f"/api/v1/libraries/{library_id}")
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        return await self._retry_on_leader_change(_operation)

    # ============================================================================
    # Document Operations
    # ============================================================================

    async def create_document(
        self,
        library_id: str,
        title: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a new document in a library.

        Args:
            library_id: Library ID
            title: Document title
            content: Full document content
            metadata: Additional metadata
            idempotency_key: Optional idempotency key (auto-generated if not provided)

        Returns:
            Document response with document_id and timestamps
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        # Auto-generate idempotency key if not provided
        if idempotency_key is None:
            idempotency_key = generate_idempotency_key()

        payload = {
            "title": title,
            "content": content,
            "metadata": metadata or {},
        }

        async def _operation() -> dict[str, Any]:
            try:
                response = await self.client.post(
                    f"/api/v1/libraries/{library_id}/documents",
                    json=payload,
                    headers={"Idempotency-Key": idempotency_key},
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        # Wrap with retry logic, then leader failover
        async def _with_retry() -> dict[str, Any]:
            return await retry_with_backoff(_operation, self.retry_config, idempotency_key)

        return await self._retry_on_leader_change(_with_retry)

    async def get_document(self, document_id: str) -> dict[str, Any]:
        """Get document by ID.

        Args:
            document_id: Document ID

        Returns:
            Document response
        """
        try:
            response = await self.client.get(f"/api/v1/documents/{document_id}")
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_documents(self, library_id: str, page: int = 1) -> list[dict[str, Any]]:
        """List all documents in a library with pagination.

        Args:
            library_id: Library ID
            page: Page number (1-indexed, default: 1)

        Returns:
            List of document responses (extracts data from paginated response)
        """
        try:
            response = await self.client.get(
                f"/api/v1/libraries/{library_id}/documents", params={"page": page}
            )
            response.raise_for_status()
            paginated_result = response.json()
            # Extract data from paginated response for backwards compatibility
            result: list[dict[str, Any]] = paginated_result.get("data", [])
            return result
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
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if content is not None:
            payload["content"] = content
        if metadata is not None:
            payload["metadata"] = metadata

        async def _operation() -> dict[str, Any]:
            try:
                response = await self.client.put(f"/api/v1/documents/{document_id}", json=payload)
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        return await self._retry_on_leader_change(_operation)

    async def delete_document(self, document_id: str) -> None:
        """Delete document and all associated chunks.

        Args:
            document_id: Document ID
        """

        async def _operation() -> None:
            try:
                response = await self.client.delete(f"/api/v1/documents/{document_id}")
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        return await self._retry_on_leader_change(_operation)

    # ============================================================================
    # Chunk Operations
    # ============================================================================

    async def create_chunk(
        self,
        document_id: str,
        vector: list[float],
        start_offset: int | None = None,
        end_offset: int | None = None,
        content: str | None = None,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a new chunk in a document.

        Chunks store character offsets into the document content rather than
        duplicating the content. This reduces storage and makes the document
        the single source of truth. Content is extracted on-demand using offsets.

        Args:
            document_id: Document ID
            vector: Embedding vector
            start_offset: Start character position in document (required if content not provided)
            end_offset: End character position in document (required if content not provided)
            content: Optional text content (for backward compatibility)
            metadata: Additional metadata
            idempotency_key: Optional idempotency key (auto-generated if not provided)

        Returns:
            Chunk response with chunk_id and timestamps
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        # Auto-generate idempotency key if not provided
        if idempotency_key is None:
            idempotency_key = generate_idempotency_key()

        # Build payload - prefer offsets over content
        if start_offset is not None and end_offset is not None:
            payload = {
                "start_offset": start_offset,
                "end_offset": end_offset,
                "vector": vector,
                "metadata": metadata or {},
            }
            if content:
                payload["content"] = content  # Optional
        elif content is not None:
            # Backward compatibility: content without offsets
            payload = {
                "content": content,
                "start_offset": 0,
                "end_offset": len(content),
                "vector": vector,
                "metadata": metadata or {},
            }
        else:
            raise ValueError("Either (start_offset, end_offset) or content must be provided")

        async def _operation() -> dict[str, Any]:
            try:
                response = await self.client.post(
                    f"/api/v1/documents/{document_id}/chunks",
                    json=payload,
                    headers={"Idempotency-Key": idempotency_key},
                )
                response.raise_for_status()
                result: dict[str, Any] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        # Wrap with retry logic, then leader failover
        async def _with_retry() -> dict[str, Any]:
            return await retry_with_backoff(_operation, self.retry_config, idempotency_key)

        return await self._retry_on_leader_change(_with_retry)

    async def replace_all_chunks(
        self,
        document_id: str,
        chunks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Replace all chunks in a document with a new set of chunks.

        This is an atomic operation that validates all chunks first, then deletes
        all existing chunks and creates the new ones. If validation fails for any
        chunk, no changes are made.

        Args:
            document_id: Document ID
            chunks: List of chunk dicts, each containing:
                - start_offset: Start character position in document
                - end_offset: End character position in document
                - vector: Embedding vector
                - metadata: Optional additional metadata

        Returns:
            List of created chunk responses with chunk_ids and timestamps

        Example:
            >>> chunks = [
            ...     {
            ...         "start_offset": 0,
            ...         "end_offset": 100,
            ...         "vector": [0.1, 0.2, 0.3],
            ...         "metadata": {"chunk_index": 0}
            ...     },
            ...     {
            ...         "start_offset": 101,
            ...         "end_offset": 200,
            ...         "vector": [0.4, 0.5, 0.6],
            ...         "metadata": {"chunk_index": 1}
            ...     }
            ... ]
            >>> await client.replace_all_chunks(document_id, chunks)
        """
        if not self._client:
            raise VectorDBConnectionError("Client not initialized. Use async context manager.")

        payload = {"chunks": chunks}

        async def _operation() -> list[dict[str, Any]]:
            try:
                response = await self.client.put(
                    f"/api/v1/documents/{document_id}/chunks",
                    json=payload,
                )
                response.raise_for_status()
                result: list[dict[str, Any]] = response.json()
                return result
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        # Wrap with retry logic, then leader failover
        # No idempotency key needed for PUT (naturally idempotent)
        async def _with_retry() -> list[dict[str, Any]]:
            return await retry_with_backoff(_operation, self.retry_config, idempotency_key=None)

        return await self._retry_on_leader_change(_with_retry)

    async def get_chunk(self, chunk_id: str) -> dict[str, Any]:
        """Get chunk by ID.

        Args:
            chunk_id: Chunk ID

        Returns:
            Chunk response including vector
        """
        try:
            response = await self.client.get(f"/api/v1/chunks/{chunk_id}")
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def list_chunks(self, document_id: str, page: int = 1) -> list[dict[str, Any]]:
        """List all chunks in a document with pagination.

        Args:
            document_id: Document ID
            page: Page number (1-indexed, default: 1)

        Returns:
            List of chunk responses (extracts data from paginated response)
        """
        try:
            response = await self.client.get(
                f"/api/v1/documents/{document_id}/chunks", params={"page": page}
            )
            response.raise_for_status()
            paginated_result = response.json()
            # Extract data from paginated response for backwards compatibility
            result: list[dict[str, Any]] = paginated_result.get("data", [])
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def delete_chunk(self, chunk_id: str) -> None:
        """Delete a chunk.

        Args:
            chunk_id: Chunk ID
        """

        async def _operation() -> None:
            try:
                response = await self.client.delete(f"/api/v1/chunks/{chunk_id}")
                response.raise_for_status()
            except httpx.HTTPStatusError as e:
                self._handle_error(e.response)
            except httpx.RequestError as e:
                raise VectorDBConnectionError(f"Connection error: {e}")

        return await self._retry_on_leader_change(_operation)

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
        payload = {
            "query_vector": query_vector,
            "k": k,
            "filters": filters or {},
            "include_vectors": include_vectors,
        }

        try:
            response = await self.client.post(
                f"/api/v1/libraries/{library_id}/search", json=payload
            )
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def search_text(
        self,
        library_id: str,
        query_text: str,
        k: int = 10,
        filters: dict[str, Any] | None = None,
        include_vectors: bool = False,
    ) -> dict[str, Any]:
        """Perform text-based similarity search.

        Converts natural language query to embeddings and performs k-NN search.

        Args:
            library_id: Library ID to search
            query_text: Natural language query text
            k: Number of results to return (default: 10, max: 1000)
            filters: Optional metadata filters
            include_vectors: Whether to include vectors in response (default: False)

        Returns:
            Search response with results, total count, and query dimension

        Example:
            results = await client.search_text(
                library_id="019383e4-a7f2-7000-8000-123456789abc",
                query_text="machine learning algorithms",
                k=10,
                filters={"category": "AI"},
                include_vectors=False
            )

            for result in results["results"]:
                print(f"Score: {result['score']}, Content: {result['content']}")
        """
        payload = {
            "query_text": query_text,
            "k": k,
            "filters": filters or {},
            "include_vectors": include_vectors,
        }

        try:
            response = await self.client.post(
                f"/api/v1/libraries/{library_id}/search/text", json=payload
            )
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")

    async def rag_query(
        self,
        library_id: str,
        query_text: str,
        k: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Perform RAG (Retrieval-Augmented Generation) query using Temporal workflow.

        This method executes a durable RAG pipeline that:
        1. Generates embedding from query text (Cohere API)
        2. Performs vector search to retrieve relevant chunks
        3. Re-ranks chunks for better relevance (Cohere Rerank API)
        4. Generates answer using LLM (AWS Bedrock)

        The workflow is durable and survives API failures and server crashes,
        with automatic retry and observable progress via Temporal UI.

        Args:
            library_id: Library ID to query
            query_text: Natural language question
            k: Number of source documents to retrieve (default: 5, max: 20)
            filters: Optional metadata filters

        Returns:
            RAG response with generated answer, sources, and workflow tracking

        Example:
            result = await client.rag_query(
                library_id="019383e4-a7f2-7000-8000-123456789abc",
                query_text="What are the principles of quantum mechanics?",
                k=5,
                filters={"category": "physics"}
            )

            print(f"Answer: {result['answer']}")
            for source in result['sources']:
                print(f"Source: {source['content']} (score: {source['score']})")
        """
        payload = {
            "query_text": query_text,
            "k": k,
            "filters": filters or {},
        }

        try:
            response = await self.client.post(f"/api/v1/libraries/{library_id}/rag", json=payload)
            response.raise_for_status()
            result: dict[str, Any] = response.json()
            return result
        except httpx.HTTPStatusError as e:
            self._handle_error(e.response)
        except httpx.RequestError as e:
            raise VectorDBConnectionError(f"Connection error: {e}")
