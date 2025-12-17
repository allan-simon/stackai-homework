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
def search_service(library_repo, chunk_repo, document_repo, index_manager):
    """Create a search service."""
    return SearchService(library_repo, chunk_repo, document_repo, index_manager)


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
    """Create a test document with content for offset-based chunks."""
    # Content that tests will extract from using offsets
    # Each test will use specific offsets to extract their needed content
    content_pieces = [
        "Target chunk",  # 0-12
        "Perfect match",  # 12-25
        "Close match",  # 25-36
        "Medium match",  # 36-48
        "Poor match",  # 48-58
        "Very poor match",  # 58-73
        "Test",  # 73-77
        "Python chunk",  # 77-89
        "Python old",  # 89-99
        "JavaScript chunk",  # 99-115
        "John's chunk",  # 115-127
        "Jane's chunk",  # 127-139
        "Chunk 0",  # 139-146
        "Chunk 1",  # 146-153
        "Chunk 2",  # 153-160
        "Chunk 3",  # 160-167
        "Chunk 4",  # 167-174
    ]
    document_content = "".join(content_pieces)

    document = Document.create(
        library_id=test_library.library_id,
        title="Test Document",
        content=document_content,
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
            start_offset=0,
            end_offset=12,
            vector=target_vector,
            metadata={"type": "target"},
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
        # Offsets from document: "Target chunkPerfect matchClose matchMedium matchPoor matchVery poor matchTest"
        vectors_and_offsets = [
            ([1.0, 0.0, 0.0], 12, 25),  # "Perfect match"
            ([0.9, 0.1, 0.0], 25, 36),  # "Close match"
            ([0.5, 0.5, 0.0], 36, 48),  # "Medium match"
            ([0.0, 1.0, 0.0], 48, 58),  # "Poor match"
            ([0.0, 0.0, 1.0], 58, 73),  # "Very poor match"
        ]

        for vector, start, end in vectors_and_offsets:
            chunk_data = ChunkCreate(start_offset=start, end_offset=end, vector=vector, metadata={})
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
        self, search_service, chunk_service, test_library, document_repo
    ):
        """Test that metadata filters are applied correctly (filters by document metadata)."""
        # Create documents with different metadata
        # Note: Metadata filtering now happens at document level, not chunk level
        doc1 = Document.create(
            library_id=test_library.library_id,
            title="Python 2024",
            content="Python chunk",
            metadata={"language": "python", "year": 2024},
        )
        doc2 = Document.create(
            library_id=test_library.library_id,
            title="Python 2020",
            content="Python old",
            metadata={"language": "python", "year": 2020},
        )
        doc3 = Document.create(
            library_id=test_library.library_id,
            title="JavaScript 2024",
            content="JavaScript chunk",
            metadata={"language": "javascript", "year": 2024},
        )

        doc1 = await document_repo.create(doc1)
        doc2 = await document_repo.create(doc2)
        doc3 = await document_repo.create(doc3)

        # Create chunks for each document
        await chunk_service.create_chunk(
            doc1.document_id,
            ChunkCreate(start_offset=0, end_offset=12, vector=[1.0, 0.0, 0.0], metadata={}),
        )
        await chunk_service.create_chunk(
            doc2.document_id,
            ChunkCreate(start_offset=0, end_offset=10, vector=[0.9, 0.1, 0.0], metadata={}),
        )
        await chunk_service.create_chunk(
            doc3.document_id,
            ChunkCreate(start_offset=0, end_offset=16, vector=[0.8, 0.2, 0.0], metadata={}),
        )

        # Search with filter for Python documents from 2024
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"language": "python", "year": 2024}
        )
        response = await search_service.search(test_library.library_id, request)

        # Should only return chunks from the matching document
        assert response.total == 1
        assert response.results[0].content == "Python chunk"
        assert response.results[0].document_id == doc1.document_id

    @pytest.mark.asyncio
    async def test_search_with_nested_metadata_filters(
        self, search_service, chunk_service, test_library, document_repo
    ):
        """Test that nested metadata filters work with dot notation (filters by document metadata)."""
        # Create documents with nested metadata
        doc1 = Document.create(
            library_id=test_library.library_id,
            title="John's document",
            content="John's chunk",
            metadata={"author": {"name": "John", "age": 30}},
        )
        doc2 = Document.create(
            library_id=test_library.library_id,
            title="Jane's document",
            content="Jane's chunk",
            metadata={"author": {"name": "Jane", "age": 25}},
        )

        doc1 = await document_repo.create(doc1)
        doc2 = await document_repo.create(doc2)

        # Create chunks for each document
        await chunk_service.create_chunk(
            doc1.document_id,
            ChunkCreate(start_offset=0, end_offset=12, vector=[1.0, 0.0, 0.0], metadata={}),
        )
        await chunk_service.create_chunk(
            doc2.document_id,
            ChunkCreate(start_offset=0, end_offset=12, vector=[0.9, 0.1, 0.0], metadata={}),
        )

        # Search with nested filter
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"author.name": "John"})
        response = await search_service.search(test_library.library_id, request)

        # Should only return chunks from John's document
        assert response.total == 1
        assert response.results[0].content == "John's chunk"
        assert response.results[0].document_id == doc1.document_id

    @pytest.mark.asyncio
    async def test_search_exclude_vectors_in_response(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that vectors can be excluded from response for bandwidth savings."""
        # Create a chunk (offset 73-77 for "Test")
        chunk_data = ChunkCreate(
            start_offset=73, end_offset=77, vector=[1.0, 0.0, 0.0], metadata={}
        )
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
        chunk_data = ChunkCreate(
            start_offset=73, end_offset=77, vector=[1.0, 0.0, 0.0], metadata={}
        )
        await chunk_service.create_chunk(test_document.document_id, chunk_data)

        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=1)
        response = await search_service.search(test_library.library_id, request)

        assert response.query_dimension == 3

    @pytest.mark.asyncio
    async def test_search_with_no_filters_returns_all_results(
        self, search_service, chunk_service, test_library, test_document
    ):
        """Test that search without filters returns all matching results."""
        # Create multiple chunks (offsets: 139-146, 146-153, 153-160, 160-167, 167-174)
        for i in range(5):
            start = 139 + i * 7
            end = start + 7
            chunk_data = ChunkCreate(
                start_offset=start,
                end_offset=end,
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
        self, search_service, chunk_service, test_library, document_repo
    ):
        """Test that filters reduce the number of results (filters by document metadata)."""
        # Create documents with different tags
        # 2 important documents and 3 normal documents
        docs = []
        for i in range(5):
            tag = "important" if i < 2 else "normal"
            doc = Document.create(
                library_id=test_library.library_id,
                title=f"Document {i}",
                content=f"Content for document {i}",
                metadata={"tag": tag},
            )
            doc = await document_repo.create(doc)
            docs.append(doc)

            # Create chunk for this document
            chunk_data = ChunkCreate(
                start_offset=0,
                end_offset=len(doc.content),
                vector=[1.0 - i * 0.1, i * 0.1, 0.0],
                metadata={},
            )
            await chunk_service.create_chunk(doc.document_id, chunk_data)

        # Search with filter for important documents
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"tag": "important"})
        response = await search_service.search(test_library.library_id, request)

        # Should only return 2 chunks (from 2 important documents)
        assert response.total == 2
        # Verify the results are from important documents
        returned_doc_ids = {result.document_id for result in response.results}
        important_doc_ids = {docs[0].document_id, docs[1].document_id}
        assert returned_doc_ids == important_doc_ids
