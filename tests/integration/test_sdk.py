"""Integration tests for VectorDB Python SDK.

These tests use ASGI transport to test the SDK against the FastAPI app
without requiring a running server.
"""

import random

import pytest
from httpx import ASGITransport

from vectordb.main import app
from vectordb_sdk import (
    VectorDBClient,
    VectorDBError,
    VectorDBNotFoundError,
    VectorDBValidationError,
)


@pytest.fixture
async def client(test_db, override_dependencies):
    """Create SDK client for testing with ASGI transport.

    Uses the same test fixtures as other integration tests to avoid
    needing a real server.
    """
    transport = ASGITransport(app=app)
    async with VectorDBClient(
        base_url="http://test",
        transport=transport,
    ) as client:
        yield client


@pytest.fixture
async def library(client):
    """Create a test library."""
    lib = await client.create_library(
        name=f"test-lib-{random.randint(1000, 9999)}",
        description="Test library",
        vector_dimension=384,
        index_type="flat",
    )
    yield lib
    # Cleanup
    try:
        await client.delete_library(lib["library_id"])
    except VectorDBNotFoundError:
        pass  # Already deleted


@pytest.fixture
async def document(client, library):
    """Create a test document with content for offset-based chunks."""
    # Document content includes the test chunk content
    doc = await client.create_document(
        library_id=library["library_id"],
        title="Test Document",
        content="Test chunk contentThis is additional test document content.",
    )
    yield doc


@pytest.fixture
async def chunk(client, library, document):
    """Create a test chunk."""
    random.seed(42)
    vector = [random.random() for _ in range(384)]

    chunk_obj = await client.create_chunk(
        document_id=document["document_id"],
        content="Test chunk content",
        vector=vector,
    )
    yield chunk_obj


# ============================================================================
# Library Tests
# ============================================================================


class TestLibraryOperations:
    """Test library CRUD operations."""

    async def test_create_library(self, client):
        """Test creating a library."""
        library = await client.create_library(
            name=f"test-create-{random.randint(1000, 9999)}",
            description="Test library creation",
            vector_dimension=768,
            index_type="ivf",
            index_config={"nlist": 100, "nprobe": 10},
            metadata={"test": True},
        )

        assert "library_id" in library
        assert library["name"].startswith("test-create-")
        assert library["description"] == "Test library creation"
        assert library["vector_dimension"] == 768
        assert library["index_type"] == "ivf"
        assert library["index_config"]["nlist"] == 100
        assert library["metadata"]["test"] is True
        assert library["document_count"] == 0
        assert library["chunk_count"] == 0

        # Cleanup
        await client.delete_library(library["library_id"])

    async def test_get_library(self, client, library):
        """Test retrieving a library by ID."""
        fetched = await client.get_library(library["library_id"])

        assert fetched["library_id"] == library["library_id"]
        assert fetched["name"] == library["name"]
        assert fetched["vector_dimension"] == library["vector_dimension"]

    async def test_get_nonexistent_library(self, client):
        """Test retrieving a library that doesn't exist."""
        with pytest.raises(VectorDBNotFoundError):
            await client.get_library("019383e4-0000-0000-0000-000000000000")

    async def test_list_libraries(self, client, library):
        """Test listing all libraries."""
        libraries = await client.list_libraries()

        assert isinstance(libraries, list)
        assert len(libraries) >= 1
        library_ids = [lib["library_id"] for lib in libraries]
        assert library["library_id"] in library_ids

    async def test_update_library(self, client, library):
        """Test updating a library."""
        updated = await client.update_library(
            library_id=library["library_id"],
            name="updated-name",
            description="Updated description",
            metadata={"updated": True},
        )

        assert updated["library_id"] == library["library_id"]
        assert updated["name"] == "updated-name"
        assert updated["description"] == "Updated description"
        assert updated["metadata"]["updated"] is True

    async def test_delete_library(self, client):
        """Test deleting a library."""
        # Create library
        library = await client.create_library(
            name=f"test-delete-{random.randint(1000, 9999)}",
            description="Test deletion",
            vector_dimension=384,
        )

        # Delete library
        await client.delete_library(library["library_id"])

        # Verify it's gone
        with pytest.raises(VectorDBNotFoundError):
            await client.get_library(library["library_id"])


# ============================================================================
# Document Tests
# ============================================================================


class TestDocumentOperations:
    """Test document CRUD operations."""

    async def test_create_document(self, client, library):
        """Test creating a document."""
        document = await client.create_document(
            library_id=library["library_id"],
            title="Test Document",
            content="This is a test document with some content.",
            metadata={"author": "Test Author", "category": "test"},
        )

        assert "document_id" in document
        assert document["library_id"] == library["library_id"]
        assert document["title"] == "Test Document"
        assert "This is a test" in document["content"]
        assert document["metadata"]["author"] == "Test Author"
        assert document["chunk_ids"] == []

    async def test_get_document(self, client, document):
        """Test retrieving a document by ID."""
        fetched = await client.get_document(document["document_id"])

        assert fetched["document_id"] == document["document_id"]
        assert fetched["title"] == document["title"]
        assert fetched["content"] == document["content"]

    async def test_list_documents(self, client, library, document):
        """Test listing documents in a library."""
        documents = await client.list_documents(library["library_id"])

        assert isinstance(documents, list)
        assert len(documents) >= 1
        doc_ids = [doc["document_id"] for doc in documents]
        assert document["document_id"] in doc_ids

    async def test_update_document(self, client, document):
        """Test updating a document."""
        updated = await client.update_document(
            document_id=document["document_id"],
            title="Updated Title",
            metadata={"updated": True},
        )

        assert updated["document_id"] == document["document_id"]
        assert updated["title"] == "Updated Title"
        assert updated["metadata"]["updated"] is True

    async def test_delete_document(self, client, library):
        """Test deleting a document."""
        # Create document
        document = await client.create_document(
            library_id=library["library_id"],
            title="Delete Test",
            content="To be deleted",
        )

        # Delete document
        await client.delete_document(document["document_id"])

        # Verify it's gone
        with pytest.raises(VectorDBNotFoundError):
            await client.get_document(document["document_id"])


# ============================================================================
# Chunk Tests
# ============================================================================


class TestChunkOperations:
    """Test chunk CRUD operations."""

    async def test_create_chunk(self, client, library, document):
        """Test creating a chunk."""
        random.seed(42)
        vector = [random.random() for _ in range(384)]

        chunk = await client.create_chunk(
            document_id=document["document_id"],
            content="Test chunk content",
            vector=vector,
            metadata={"chunk_index": 0, "section": "intro"},
        )

        assert "chunk_id" in chunk
        assert chunk["document_id"] == document["document_id"]
        assert chunk["content"] == "Test chunk content"
        assert len(chunk["vector"]) == 384
        assert chunk["metadata"]["chunk_index"] == 0

    async def test_create_chunk_invalid_dimension(self, client, library, document):
        """Test creating a chunk with wrong vector dimension."""
        vector = [0.1, 0.2, 0.3]  # Wrong dimension (3 instead of 384)

        # API returns 400 Bad Request for dimension mismatch
        with pytest.raises((VectorDBValidationError, VectorDBError)):
            await client.create_chunk(
                document_id=document["document_id"],
                content="Test",
                vector=vector,
            )

    async def test_get_chunk(self, client, chunk):
        """Test retrieving a chunk by ID."""
        fetched = await client.get_chunk(chunk["chunk_id"])

        assert fetched["chunk_id"] == chunk["chunk_id"]
        assert fetched["content"] == chunk["content"]
        assert len(fetched["vector"]) == 384

    async def test_list_chunks(self, client, document, chunk):
        """Test listing chunks in a document."""
        chunks = await client.list_chunks(document["document_id"])

        assert isinstance(chunks, list)
        assert len(chunks) >= 1
        chunk_ids = [c["chunk_id"] for c in chunks]
        assert chunk["chunk_id"] in chunk_ids

    async def test_delete_chunk(self, client, library, document):
        """Test deleting a chunk."""
        # Create chunk
        random.seed(42)
        vector = [random.random() for _ in range(384)]
        chunk = await client.create_chunk(
            document_id=document["document_id"],
            content="Delete me",
            vector=vector,
        )

        # Delete chunk
        await client.delete_chunk(chunk["chunk_id"])

        # Verify it's gone
        with pytest.raises(VectorDBNotFoundError):
            await client.get_chunk(chunk["chunk_id"])


# ============================================================================
# Search Tests
# ============================================================================
# NOTE: Search functionality not yet implemented in backend (Phase 5)
# These tests are commented out until search endpoint is available


@pytest.mark.skip(reason="Search endpoint not yet implemented (Phase 5)")
class TestSearchOperations:
    """Test vector similarity search."""

    async def test_search_basic(self, client, library, chunk):
        """Test basic similarity search."""
        random.seed(42)
        query_vector = [random.random() for _ in range(384)]

        results = await client.search(
            library_id=library["library_id"],
            query_vector=query_vector,
            k=10,
        )

        assert "results" in results
        assert "total" in results
        assert "query_dimension" in results
        assert results["query_dimension"] == 384
        assert len(results["results"]) >= 1

        # Check result structure
        first_result = results["results"][0]
        assert "chunk_id" in first_result
        assert "content" in first_result
        assert "score" in first_result
        assert 0.0 <= first_result["score"] <= 1.0

    async def test_search_with_k(self, client, library, chunk):
        """Test search with different k values."""
        random.seed(42)
        query_vector = [random.random() for _ in range(384)]

        # Search with k=1
        results = await client.search(
            library_id=library["library_id"],
            query_vector=query_vector,
            k=1,
        )

        assert len(results["results"]) <= 1

    async def test_search_include_vectors(self, client, library, chunk):
        """Test search with include_vectors option."""
        random.seed(42)
        query_vector = [random.random() for _ in range(384)]

        # Without vectors
        results_no_vec = await client.search(
            library_id=library["library_id"],
            query_vector=query_vector,
            k=10,
            include_vectors=False,
        )

        # With vectors
        results_with_vec = await client.search(
            library_id=library["library_id"],
            query_vector=query_vector,
            k=10,
            include_vectors=True,
        )

        assert len(results_with_vec["results"]) == len(results_no_vec["results"])
        if results_with_vec["results"]:
            assert "vector" in results_with_vec["results"][0]

    async def test_search_empty_library(self, client, library):
        """Test search in empty library (no chunks)."""
        random.seed(42)
        query_vector = [random.random() for _ in range(384)]

        results = await client.search(
            library_id=library["library_id"],
            query_vector=query_vector,
            k=10,
        )

        assert results["total"] == 0
        assert results["results"] == []

    async def test_search_invalid_dimension(self, client, library):
        """Test search with wrong vector dimension."""
        query_vector = [0.1, 0.2, 0.3]  # Wrong dimension

        with pytest.raises(VectorDBValidationError):
            await client.search(
                library_id=library["library_id"],
                query_vector=query_vector,
                k=10,
            )


# ============================================================================
# Integration Tests (Full Workflow)
# ============================================================================


@pytest.mark.skip(reason="Search endpoint not yet implemented (Phase 5)")
class TestFullWorkflow:
    """Test complete workflows combining multiple operations."""

    async def test_complete_workflow(self, client):
        """Test a complete workflow from library creation to search."""
        random.seed(42)

        # Create library
        library = await client.create_library(
            name=f"workflow-test-{random.randint(1000, 9999)}",
            description="Workflow test",
            vector_dimension=128,
        )

        try:
            # Create document
            document = await client.create_document(
                library_id=library["library_id"],
                title="Workflow Document",
                content="Full workflow test content",
            )

            # Create multiple chunks
            chunk_contents = [
                "First chunk of content",
                "Second chunk with different text",
                "Third chunk about vector databases",
            ]

            for i, content in enumerate(chunk_contents):
                vector = [random.random() for _ in range(128)]
                await client.create_chunk(
                    document_id=document["document_id"],
                    content=content,
                    vector=vector,
                    metadata={"index": i},
                )

            # Verify library stats
            updated_library = await client.get_library(library["library_id"])
            assert updated_library["document_count"] >= 1
            assert updated_library["chunk_count"] >= 3

            # Search
            query_vector = [random.random() for _ in range(128)]
            results = await client.search(
                library_id=library["library_id"],
                query_vector=query_vector,
                k=5,
            )

            assert results["total"] >= 3
            assert len(results["results"]) >= 3

            # Verify results are sorted by score
            scores = [r["score"] for r in results["results"]]
            assert scores == sorted(scores, reverse=True)

        finally:
            # Cleanup
            await client.delete_library(library["library_id"])
