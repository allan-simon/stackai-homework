"""Integration tests for SearchService.

These tests verify k-NN search functionality with real database and indexes.
"""

from pathlib import Path

import pytest

from vectordb.domain.exceptions import ResourceNotFoundError, ValidationError
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.schemas.chunk import ChunkCreate
from vectordb.domain.schemas.search import SearchRequest
from vectordb.repositories.chunk import ChunkRepository
from vectordb.repositories.document import DocumentRepository
from vectordb.repositories.library import LibraryRepository
from vectordb.services.chunk_service import ChunkService
from vectordb.services.index_manager import IndexManager
from vectordb.services.search_service import SearchService
from vectordb.storage.database import Database


@pytest.fixture
async def db(tmp_path: Path):
    """Create a temporary test database."""
    db_path = tmp_path / "test_search.db"
    database = Database(db_path)
    await database.initialize()
    yield database
    await database.close()


@pytest.fixture
def library_repo(db):
    """Create a library repository."""
    return LibraryRepository(db)


@pytest.fixture
def document_repo(db):
    """Create a document repository."""
    return DocumentRepository(db)


@pytest.fixture
def chunk_repo(db):
    """Create a chunk repository."""
    return ChunkRepository(db)


@pytest.fixture
def index_manager(library_repo):
    """Create an index manager."""
    return IndexManager(library_repo)


@pytest.fixture
def chunk_service(chunk_repo, document_repo, library_repo, index_manager):
    """Create a chunk service."""
    return ChunkService(chunk_repo, document_repo, library_repo, index_manager)


@pytest.fixture
def search_service(library_repo, chunk_repo, index_manager):
    """Create a search service."""
    return SearchService(library_repo, chunk_repo, index_manager)


@pytest.fixture
async def test_library(library_repo):
    """Create a test library with 3D vectors."""
    library = Library.create(
        name="search_test_lib",
        description="Library for search testing",
        vector_dimension=3,
        index_type="flat",
    )
    return await library_repo.create(library)


@pytest.fixture
async def test_document(document_repo, test_library):
    """Create a test document."""
    document = Document.create(
        library_id=test_library.library_id,
        title="Test Document",
        content="Document for search testing",
        metadata={"source": "test"},
    )
    return await document_repo.create(document)


class TestSearchService:
    """Integration tests for SearchService."""

    @pytest.mark.asyncio
    async def test_search_finds_similar_vectors(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that search finds vectors with high similarity."""
        # Create a chunk with a specific vector
        target_vector = [1.0, 0.0, 0.0]
        chunk_data = ChunkCreate(
            content="Target chunk", vector=target_vector, metadata={"type": "target"}
        )
        await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search with the same vector
        request = SearchRequest(query_vector=target_vector, k=1)
        response = await search_service.search(test_library.library_id, request)

        # Should find the exact match
        assert response.total == 1
        assert len(response.results) == 1
        assert response.results[0].score > 0.99
        assert response.results[0].content == "Target chunk"

    @pytest.mark.asyncio
    async def test_search_returns_top_k_results(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that search returns k most similar results."""
        # Create multiple chunks with varying similarity to [1, 0, 0]
        vectors_and_content = [
            ([1.0, 0.0, 0.0], "Perfect match"),
            ([0.9, 0.1, 0.0], "Close match"),
            ([0.5, 0.5, 0.0], "Medium match"),
            ([0.0, 1.0, 0.0], "Poor match"),
            ([0.0, 0.0, 1.0], "Very poor match"),
        ]

        for vector, content in vectors_and_content:
            chunk_data = ChunkCreate(content=content, vector=vector, metadata={})
            await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search for top 3 results
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=3)
        response = await search_service.search(test_library.library_id, request)

        # Should return exactly 3 results
        assert response.total == 3
        assert len(response.results) == 3

        # Results should be sorted by score (highest first)
        assert response.results[0].score > response.results[1].score
        assert response.results[1].score > response.results[2].score

        # First result should be the perfect match
        assert response.results[0].content == "Perfect match"
        assert response.results[0].score > 0.99

    @pytest.mark.asyncio
    async def test_search_with_metadata_filters(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that metadata filters are applied correctly."""
        # Create chunks with different metadata
        chunks_data = [
            ([1.0, 0.0, 0.0], "Python chunk", {"language": "python", "year": 2024}),
            ([0.9, 0.1, 0.0], "Python old", {"language": "python", "year": 2020}),
            ([0.8, 0.2, 0.0], "JavaScript chunk", {"language": "javascript", "year": 2024}),
        ]

        for vector, content, metadata in chunks_data:
            chunk_data = ChunkCreate(content=content, vector=vector, metadata=metadata)
            await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search with filter for Python chunks from 2024
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"language": "python", "year": 2024}
        )
        response = await search_service.search(test_library.library_id, request)

        # Should only return the one matching chunk
        assert response.total == 1
        assert response.results[0].content == "Python chunk"
        assert response.results[0].metadata["language"] == "python"
        assert response.results[0].metadata["year"] == 2024

    @pytest.mark.asyncio
    async def test_search_with_nested_metadata_filters(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that nested metadata filters work with dot notation."""
        # Create chunks with nested metadata
        chunks_data = [
            ([1.0, 0.0, 0.0], "John's chunk", {"author": {"name": "John", "age": 30}}),
            ([0.9, 0.1, 0.0], "Jane's chunk", {"author": {"name": "Jane", "age": 25}}),
        ]

        for vector, content, metadata in chunks_data:
            chunk_data = ChunkCreate(content=content, vector=vector, metadata=metadata)
            await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search with nested filter
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"author.name": "John"})
        response = await search_service.search(test_library.library_id, request)

        # Should only return John's chunk
        assert response.total == 1
        assert response.results[0].content == "John's chunk"

    @pytest.mark.asyncio
    async def test_search_exclude_vectors_in_response(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that vectors can be excluded from response for bandwidth savings."""
        # Create a chunk
        chunk_data = ChunkCreate(content="Test", vector=[1.0, 0.0, 0.0], metadata={})
        await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search with include_vectors=False (default)
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=1, include_vectors=False)
        response = await search_service.search(test_library.library_id, request)

        # Vector should be empty
        assert response.results[0].vector == []

        # Search with include_vectors=True
        request_with_vectors = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=1, include_vectors=True
        )
        response_with_vectors = await search_service.search(
            test_library.library_id, request_with_vectors
        )

        # Vector should be included
        assert len(response_with_vectors.results[0].vector) == 3
        assert response_with_vectors.results[0].vector == [1.0, 0.0, 0.0]

    @pytest.mark.asyncio
    async def test_search_empty_library_returns_no_results(self, search_service, test_library):
        """Test that searching an empty library returns no results."""
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10)
        response = await search_service.search(test_library.library_id, request)

        assert response.total == 0
        assert len(response.results) == 0
        assert response.query_dimension == 3

    @pytest.mark.asyncio
    async def test_search_nonexistent_library_raises_error(self, search_service):
        """Test that searching a nonexistent library raises ResourceNotFoundError."""
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10)

        with pytest.raises(ResourceNotFoundError, match="Library"):
            await search_service.search("nonexistent-lib-id", request)

    @pytest.mark.asyncio
    async def test_search_wrong_vector_dimension_raises_error(self, search_service, test_library):
        """Test that wrong vector dimension raises ValidationError."""
        # Library expects 3D vectors, but query has 2D
        request = SearchRequest(query_vector=[1.0, 0.0], k=10)

        with pytest.raises(ValidationError, match="dimension"):
            await search_service.search(test_library.library_id, request)

    @pytest.mark.asyncio
    async def test_search_response_includes_query_dimension(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that response includes the query vector dimension."""
        chunk_data = ChunkCreate(content="Test", vector=[1.0, 0.0, 0.0], metadata={})
        await chunk_service.create_chunk(test_document.document_id, chunk_data)

        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=1)
        response = await search_service.search(test_library.library_id, request)

        assert response.query_dimension == 3

    @pytest.mark.asyncio
    async def test_search_with_no_filters_returns_all_results(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that search without filters returns all matching results."""
        # Create multiple chunks
        for i in range(5):
            chunk_data = ChunkCreate(
                content=f"Chunk {i}",
                vector=[1.0 - i * 0.1, i * 0.1, 0.0],
                metadata={"index": i},
            )
            await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search without filters
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10)
        response = await search_service.search(test_library.library_id, request)

        # Should return all 5 chunks
        assert response.total == 5
        assert len(response.results) == 5

    @pytest.mark.asyncio
    async def test_search_filters_reduce_result_count(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that filters reduce the number of results."""
        # Create chunks with different tags
        for i in range(5):
            tag = "important" if i < 2 else "normal"
            chunk_data = ChunkCreate(
                content=f"Chunk {i}",
                vector=[1.0 - i * 0.1, i * 0.1, 0.0],
                metadata={"tag": tag},
            )
            await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Search with filter
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"tag": "important"})
        response = await search_service.search(test_library.library_id, request)

        # Should only return 2 chunks
        assert response.total == 2
        assert all(result.metadata["tag"] == "important" for result in response.results)
