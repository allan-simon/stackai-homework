"""Integration tests for advanced metadata filtering in search.

Tests all filter operators (eq, ne, gt, gte, lt, lte, in, contains) with real search operations.
"""

from pathlib import Path

import pytest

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
    db_path = tmp_path / "test_metadata_filtering.db"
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
        name="metadata_filter_test_lib",
        description="Library for metadata filtering testing",
        vector_dimension=3,
        index_type="flat",
    )
    return await library_repo.create(library)


@pytest.fixture
async def test_document(document_repo, test_library):
    """Create a test document with concatenated chunk content.

    The document contains all chunk texts concatenated, so offsets can be calculated.
    """
    # Concatenate all chunk content strings
    chunk_contents = [
        "Python Tutorial 2024",
        "Advanced Python 2023",
        "Python for Data Science 2022",
        "JavaScript Basics 2024",
        "React Advanced 2023",
        "Old Tutorial 2020",
    ]

    document_content = "".join(chunk_contents)

    document = Document.create(
        library_id=test_library.library_id,
        title="Test Document",
        content=document_content,
        metadata={"source": "test"},
    )
    return await document_repo.create(document)


@pytest.fixture
async def populated_library(chunk_service, test_library, document_repo):
    """Create a library with diverse metadata for testing.

    Note: Metadata filtering now happens at document level, so each chunk
    needs to be in a separate document with its own metadata.
    """
    # Create documents with rich metadata - one document per article
    documents_data = [
        # Python articles from different years
        (
            [1.0, 0.0, 0.0],
            "Python Tutorial 2024",
            {
                "language": "python",
                "year": 2024,
                "rating": 4.8,
                "tags": ["python", "tutorial", "beginner"],
                "author": {"name": "Alice", "verified": True},
                "views": 15000,
            },
        ),
        (
            [0.9, 0.1, 0.0],
            "Advanced Python 2023",
            {
                "language": "python",
                "year": 2023,
                "rating": 4.9,
                "tags": ["python", "advanced", "expert"],
                "author": {"name": "Bob", "verified": True},
                "views": 8500,
            },
        ),
        (
            [0.8, 0.2, 0.0],
            "Python for Data Science 2022",
            {
                "language": "python",
                "year": 2022,
                "rating": 4.6,
                "tags": ["python", "data-science", "ml"],
                "author": {"name": "Charlie", "verified": False},
                "views": 12000,
            },
        ),
        # JavaScript articles
        (
            [0.7, 0.3, 0.0],
            "JavaScript Basics 2024",
            {
                "language": "javascript",
                "year": 2024,
                "rating": 4.5,
                "tags": ["javascript", "web", "frontend"],
                "author": {"name": "David", "verified": True},
                "views": 9000,
            },
        ),
        (
            [0.6, 0.4, 0.0],
            "React Advanced 2023",
            {
                "language": "javascript",
                "year": 2023,
                "rating": 4.7,
                "tags": ["javascript", "react", "frontend"],
                "author": {"name": "Eve", "verified": True},
                "views": 20000,
            },
        ),
        # Archived content
        (
            [0.5, 0.5, 0.0],
            "Old Tutorial 2020",
            {
                "language": "python",
                "year": 2020,
                "rating": 3.8,
                "tags": ["python", "legacy"],
                "author": {"name": "Frank", "verified": False},
                "views": 2000,
                "archived": True,
            },
        ),
    ]

    # Create one document per article with metadata at document level
    for vector, title, metadata in documents_data:
        # Create document with metadata
        document = Document.create(
            library_id=test_library.library_id,
            title=title,
            content=title,  # Use title as content for simplicity
            metadata=metadata,
        )
        document = await document_repo.create(document)

        # Create single chunk for this document (no chunk metadata needed)
        chunk_data = ChunkCreate(
            start_offset=0,
            end_offset=len(title),
            vector=vector,
            metadata={},  # Chunk metadata is empty, document metadata is what matters
        )
        await chunk_service.create_chunk(document.document_id, chunk_data)

    return test_library


class TestAdvancedMetadataFiltering:
    """Integration tests for advanced metadata filtering operators."""

    @pytest.mark.asyncio
    async def test_greater_than_filter(self, search_service, populated_library):
        """Test greater than (gt) operator."""
        # Find articles with rating > 4.7
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"rating": {"gt": 4.7}})
        response = await search_service.search(populated_library.library_id, request)

        # Should return 2 documents: Python Tutorial 2024 (4.8) and Advanced Python 2023 (4.9)
        assert response.total == 2
        # Verify by checking the returned content matches expected documents
        contents = {r.content for r in response.results}
        assert "Python Tutorial 2024" in contents
        assert "Advanced Python 2023" in contents

    @pytest.mark.asyncio
    async def test_greater_than_or_equal_filter(self, search_service, populated_library):
        """Test greater than or equal (gte) operator."""
        # Find articles from 2023 onwards
        request = SearchRequest(query_vector=[1.0, 0.0, 0.0], k=10, filters={"year": {"gte": 2023}})
        response = await search_service.search(populated_library.library_id, request)

        # Should return 4 documents from 2023 and 2024
        assert response.total == 4
        contents = {r.content for r in response.results}
        expected_docs = {
            "Python Tutorial 2024",
            "Advanced Python 2023",
            "JavaScript Basics 2024",
            "React Advanced 2023",
        }
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_less_than_filter(self, search_service, populated_library):
        """Test less than (lt) operator."""
        # Find articles with views < 10000
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"views": {"lt": 10000}}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 3 documents: Advanced Python (8500), JavaScript Basics (9000), Old Tutorial (2000)
        assert response.total == 3
        contents = {r.content for r in response.results}
        expected_docs = {"Advanced Python 2023", "JavaScript Basics 2024", "Old Tutorial 2020"}
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_less_than_or_equal_filter(self, search_service, populated_library):
        """Test less than or equal (lte) operator."""
        # Find articles with rating <= 4.6
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"rating": {"lte": 4.6}}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return documents with rating <= 4.6
        assert response.total == 3
        contents = {r.content for r in response.results}
        expected_docs = {
            "Python for Data Science 2022",  # 4.6
            "JavaScript Basics 2024",  # 4.5
            "Old Tutorial 2020",  # 3.8
        }
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_not_equal_filter(self, search_service, populated_library):
        """Test not equal (ne) operator."""
        # Find non-Python articles
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"language": {"ne": "python"}}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 2 JavaScript documents
        assert response.total == 2
        contents = {r.content for r in response.results}
        expected_docs = {"JavaScript Basics 2024", "React Advanced 2023"}
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_in_operator_filter(self, search_service, populated_library):
        """Test in operator with list of values."""
        # Find articles from 2022 or 2024
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"year": {"in": [2022, 2024]}}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 3 documents: 2 from 2024, 1 from 2022
        assert response.total == 3
        contents = {r.content for r in response.results}
        expected_docs = {
            "Python Tutorial 2024",
            "JavaScript Basics 2024",
            "Python for Data Science 2022",
        }
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_contains_operator_filter(self, search_service, populated_library):
        """Test contains operator for array fields."""
        # Find articles with "advanced" tag
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"tags": {"contains": "advanced"}}
        )
        response = await search_service.search(populated_library.library_id, request)

        assert response.total == 1  # Advanced Python 2023
        assert response.results[0].content == "Advanced Python 2023"

    @pytest.mark.asyncio
    async def test_multiple_operator_filters(self, search_service, populated_library):
        """Test combining multiple operator-based filters."""
        # Find Python articles from 2023+, with high rating and views
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0],
            k=10,
            filters={
                "language": "python",
                "year": {"gte": 2023},
                "rating": {"gt": 4.7},
                "views": {"gt": 10000},
            },
        )
        response = await search_service.search(populated_library.library_id, request)

        # Only Python Tutorial 2024 matches all conditions
        # (language: python, year: 2024 >= 2023, rating: 4.8 > 4.7, views: 15000 > 10000)
        assert response.total == 1
        assert response.results[0].content == "Python Tutorial 2024"

    @pytest.mark.asyncio
    async def test_nested_field_with_operators(self, search_service, populated_library):
        """Test operators on nested fields."""
        # Find articles by verified authors
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"author.verified": True}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 4 documents by verified authors (Alice, Bob, David, Eve)
        assert response.total == 4
        contents = {r.content for r in response.results}
        expected_docs = {
            "Python Tutorial 2024",  # Alice
            "Advanced Python 2023",  # Bob
            "JavaScript Basics 2024",  # David
            "React Advanced 2023",  # Eve
        }
        assert contents == expected_docs

    @pytest.mark.asyncio
    async def test_complex_real_world_scenario(self, search_service, populated_library):
        """Test a complex real-world filtering scenario."""
        # Find popular, recent Python tutorials for beginners
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0],
            k=10,
            filters={
                "language": "python",
                "year": {"gte": 2023},
                "rating": {"gte": 4.5},
                "views": {"gte": 10000},
                "tags": {"contains": "tutorial"},
                "author.verified": True,
            },
        )
        response = await search_service.search(populated_library.library_id, request)

        # Only Python Tutorial 2024 matches all criteria
        # (language: python, year: 2024, rating: 4.8, views: 15000, tags: includes "tutorial", author verified)
        assert response.total == 1
        assert response.results[0].content == "Python Tutorial 2024"

    @pytest.mark.asyncio
    async def test_filter_with_missing_field(self, search_service, populated_library):
        """Test that filters requiring non-existent fields return no results."""
        # Filter on a field that doesn't exist
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"nonexistent_field": {"gt": 100}}
        )
        response = await search_service.search(populated_library.library_id, request)

        assert response.total == 0

    @pytest.mark.asyncio
    async def test_archived_content_filtering(self, search_service, populated_library):
        """Test filtering out archived content."""
        # Only find chunks that are NOT archived (most don't have archived field, one has it set to True)
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0], k=10, filters={"archived": {"ne": True}}
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 0 results because chunks without "archived" field are filtered out
        # (field doesn't exist means filter doesn't match)
        assert response.total == 0

    @pytest.mark.asyncio
    async def test_mix_equality_and_operators(self, search_service, populated_library):
        """Test mixing equality-based and operator-based filters."""
        request = SearchRequest(
            query_vector=[1.0, 0.0, 0.0],
            k=10,
            filters={
                "language": "python",  # Equality
                "year": {"gte": 2023},  # Operator
                "author.verified": True,  # Equality on nested field
            },
        )
        response = await search_service.search(populated_library.library_id, request)

        # Should return 2 Python documents from 2023+ by verified authors
        assert response.total == 2
        contents = {r.content for r in response.results}
        expected_docs = {"Python Tutorial 2024", "Advanced Python 2023"}
        assert contents == expected_docs
