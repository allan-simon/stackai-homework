"""Integration tests for ChunkService with IndexManager.

These tests verify actual behavior with real database and index instances,
rather than mocking. They test the full integration stack end-to-end.
"""

from pathlib import Path

import pytest

from vectordb.domain.exceptions import ResourceNotFoundError
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.schemas.chunk import ChunkCreate, ChunkUpdate
from vectordb.repositories.chunk import ChunkRepository
from vectordb.repositories.document import DocumentRepository
from vectordb.repositories.library import LibraryRepository
from vectordb.services.chunk_service import ChunkService
from vectordb.services.index_manager import IndexManager
from vectordb.storage.database import Database


@pytest.fixture
async def db(tmp_path: Path):
    """Create a temporary test database."""
    db_path = tmp_path / "test_integration.db"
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
    """Create a chunk service with all dependencies."""
    return ChunkService(chunk_repo, document_repo, library_repo, index_manager)


@pytest.fixture
async def test_library(library_repo):
    """Create a test library."""
    library = Library.create(
        name="test_lib",
        description="Integration test library",
        vector_dimension=3,  # Small dimension for testing
        index_type="flat",
    )
    created = await library_repo.create(library)
    return created


@pytest.fixture
async def test_document(document_repo, test_library):
    """Create a test document."""
    document = Document.create(
        library_id=test_library.library_id,
        title="Test Document",
        content="Test content",
        metadata={"source": "test"},
    )
    created = await document_repo.create(document)
    return created


class TestChunkServiceIndexIntegration:
    """Integration tests for ChunkService with real components."""

    @pytest.mark.asyncio
    async def test_created_chunk_is_immediately_searchable(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that a created chunk can be immediately found via index search."""
        # Create a chunk with offsets (document content: "Test content")
        vector = [0.1, 0.2, 0.3]
        chunk_data = ChunkCreate(start_offset=0, end_offset=4, vector=vector, metadata={})

        result = await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Get the index and search for the vector
        index = await index_manager.get_index(test_library.library_id)
        search_results = await index.search(vector, k=1)

        # Verify the chunk is found
        assert len(search_results) == 1
        found_chunk_id, similarity = search_results[0]
        assert found_chunk_id == result.chunk_id
        assert similarity > 0.99  # Should be nearly identical

    @pytest.mark.asyncio
    async def test_multiple_chunks_are_all_searchable(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that multiple chunks can all be searched."""
        # Create multiple chunks with different vectors
        vectors = [
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ]

        chunk_ids = []
        for i, vector in enumerate(vectors):
            # Use sequential offsets: 0-4, 4-8, 8-12
            start = i * 4
            end = start + 4
            chunk_data = ChunkCreate(
                start_offset=start, end_offset=end, vector=vector, metadata={"index": i}
            )
            result = await chunk_service.create_chunk(test_document.document_id, chunk_data)
            chunk_ids.append(result.chunk_id)

        # Get the index
        index = await index_manager.get_index(test_library.library_id)

        # Verify all chunks are in the index
        assert await index.size() == 3

        # Search for each vector and verify it finds the right chunk
        for i, vector in enumerate(vectors):
            search_results = await index.search(vector, k=1)
            assert len(search_results) == 1
            found_chunk_id, similarity = search_results[0]
            assert found_chunk_id == chunk_ids[i]
            assert similarity > 0.99

    @pytest.mark.asyncio
    async def test_updated_vector_is_searchable(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that updating a chunk's vector updates the index."""
        # Create initial chunk
        initial_vector = [1.0, 0.0, 0.0]
        chunk_data = ChunkCreate(start_offset=0, end_offset=4, vector=initial_vector, metadata={})
        chunk = await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Update with new vector
        new_vector = [0.0, 1.0, 0.0]
        update_data = ChunkUpdate(vector=new_vector)
        await chunk_service.update_chunk(chunk.chunk_id, update_data)

        # Get the index
        index = await index_manager.get_index(test_library.library_id)

        # Verify index still has exactly one entry
        assert await index.size() == 1

        # Search for the new vector - should find the chunk
        new_results = await index.search(new_vector, k=1)
        assert len(new_results) == 1
        assert new_results[0][0] == chunk.chunk_id
        assert new_results[0][1] > 0.99

        # Search for old vector - should not find it (or low similarity)
        old_results = await index.search(initial_vector, k=1)
        if old_results:
            # If found, similarity should be low
            assert old_results[0][1] < 0.1

    @pytest.mark.asyncio
    async def test_updated_content_does_not_affect_index(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that updating only content doesn't change the index."""
        # Create chunk
        vector = [1.0, 0.0, 0.0]
        chunk_data = ChunkCreate(start_offset=0, end_offset=4, vector=vector, metadata={})
        chunk = await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Get index size before update
        index = await index_manager.get_index(test_library.library_id)
        size_before = await index.size()

        # Update only content (not vector)
        update_data = ChunkUpdate(content="Updated content")
        await chunk_service.update_chunk(chunk.chunk_id, update_data)

        # Verify index size unchanged
        assert await index.size() == size_before

        # Verify original vector still finds the chunk
        search_results = await index.search(vector, k=1)
        assert len(search_results) == 1
        assert search_results[0][0] == chunk.chunk_id

    @pytest.mark.asyncio
    async def test_deleted_chunk_not_searchable(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that a deleted chunk is removed from the index."""
        # Create chunk
        vector = [1.0, 0.0, 0.0]
        chunk_data = ChunkCreate(start_offset=0, end_offset=4, vector=vector, metadata={})
        chunk = await chunk_service.create_chunk(test_document.document_id, chunk_data)

        # Verify it's in the index
        index = await index_manager.get_index(test_library.library_id)
        assert await index.size() == 1

        # Delete the chunk
        await chunk_service.delete_chunk(chunk.chunk_id)

        # Verify it's removed from the index
        assert await index.size() == 0

        # Verify searching doesn't find it
        search_results = await index.search(vector, k=1)
        assert len(search_results) == 0

    @pytest.mark.asyncio
    async def test_deleting_one_chunk_leaves_others_searchable(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that deleting one chunk doesn't affect others."""
        # Create multiple chunks
        vectors = [
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ]

        chunk_ids = []
        for i, vector in enumerate(vectors):
            # Use sequential offsets: 0-4, 4-8, 8-12
            start = i * 4
            end = start + 4
            chunk_data = ChunkCreate(start_offset=start, end_offset=end, vector=vector, metadata={})
            result = await chunk_service.create_chunk(test_document.document_id, chunk_data)
            chunk_ids.append(result.chunk_id)

        # Delete the middle chunk
        await chunk_service.delete_chunk(chunk_ids[1])

        # Get the index
        index = await index_manager.get_index(test_library.library_id)

        # Verify index has 2 chunks
        assert await index.size() == 2

        # Verify first and third chunks are still searchable
        first_results = await index.search(vectors[0], k=1)
        assert len(first_results) == 1
        assert first_results[0][0] == chunk_ids[0]

        third_results = await index.search(vectors[2], k=1)
        assert len(third_results) == 1
        assert third_results[0][0] == chunk_ids[2]

        # Verify deleted chunk is not found
        # Search for deleted vector - should not find exact match
        deleted_results = await index.search(vectors[1], k=1)
        if deleted_results:
            assert deleted_results[0][0] != chunk_ids[1]

    @pytest.mark.asyncio
    async def test_create_chunk_with_nonexistent_document_fails(self, chunk_service):
        """Test that creating a chunk with invalid document fails gracefully."""
        chunk_data = ChunkCreate(start_offset=0, end_offset=4, vector=[0.1, 0.2, 0.3], metadata={})

        with pytest.raises(ResourceNotFoundError, match="Document"):
            await chunk_service.create_chunk("nonexistent-doc-id", chunk_data)

    @pytest.mark.asyncio
    async def test_index_survives_across_operations(
        self, chunk_service, index_manager, test_document, test_library
    ):
        """Test that the index persists across multiple operations."""
        # Create a chunk
        vector1 = [1.0, 0.0, 0.0]
        chunk_data1 = ChunkCreate(start_offset=0, end_offset=6, vector=vector1, metadata={})
        chunk1 = await chunk_service.create_chunk(test_document.document_id, chunk_data1)

        # Get index (should have 1 entry)
        index = await index_manager.get_index(test_library.library_id)
        assert await index.size() == 1

        # Create another chunk
        vector2 = [0.0, 1.0, 0.0]
        chunk_data2 = ChunkCreate(start_offset=6, end_offset=12, vector=vector2, metadata={})
        chunk2 = await chunk_service.create_chunk(test_document.document_id, chunk_data2)

        # Index should now have 2 entries
        assert await index.size() == 2

        # Delete first chunk
        await chunk_service.delete_chunk(chunk1.chunk_id)

        # Index should have 1 entry
        assert await index.size() == 1

        # Verify second chunk is still searchable
        results = await index.search(vector2, k=1)
        assert len(results) == 1
        assert results[0][0] == chunk2.chunk_id
