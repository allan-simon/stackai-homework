"""Unit tests for ChunkService integration with IndexManager."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from vectordb.domain.exceptions import ResourceNotFoundError
from vectordb.domain.models.chunk import Chunk
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.schemas.chunk import ChunkCreate, ChunkUpdate
from vectordb.indexing import FlatIndex
from vectordb.services.chunk_service import ChunkService


@pytest.fixture
def mock_chunk_repo():
    """Create a mock chunk repository."""
    repo = MagicMock()
    repo.create = AsyncMock()
    repo.get_by_id = AsyncMock()
    repo.update = AsyncMock()
    repo.delete = AsyncMock()
    return repo


@pytest.fixture
def mock_document_repo():
    """Create a mock document repository."""
    repo = MagicMock()
    repo.get_by_id = AsyncMock()
    repo.add_chunk_id = AsyncMock()
    repo.remove_chunk_id = AsyncMock()
    return repo


@pytest.fixture
def mock_library_repo():
    """Create a mock library repository."""
    repo = MagicMock()
    repo.get_by_id = AsyncMock()
    return repo


@pytest.fixture
def mock_index_manager():
    """Create a mock index manager."""
    manager = MagicMock()
    manager.get_index = AsyncMock()
    return manager


@pytest.fixture
def mock_index():
    """Create a mock vector index."""
    index = MagicMock(spec=FlatIndex)
    index.insert = MagicMock()
    index.delete = MagicMock()
    index.dimension = MagicMock(return_value=384)
    return index


@pytest.fixture
def chunk_service(mock_chunk_repo, mock_document_repo, mock_library_repo, mock_index_manager):
    """Create a ChunkService instance with mocked dependencies."""
    return ChunkService(mock_chunk_repo, mock_document_repo, mock_library_repo, mock_index_manager)


@pytest.fixture
def sample_library():
    """Create a sample library."""
    return Library.create(
        name="test_lib", description="Test", vector_dimension=384, index_type="flat"
    )


@pytest.fixture
def sample_document(sample_library):
    """Create a sample document."""
    return Document.create(
        library_id=sample_library.library_id,
        title="Test Doc",
        content="Test content",
        metadata={},
    )


@pytest.fixture
def sample_chunk(sample_document):
    """Create a sample chunk."""
    return Chunk.create(
        document_id=sample_document.document_id,
        content="Test chunk",
        vector=[0.1] * 384,
        metadata={},
    )


class TestChunkServiceIndexIntegration:
    """Test ChunkService integration with IndexManager."""

    @pytest.mark.asyncio
    async def test_create_chunk_inserts_into_index(
        self,
        chunk_service,
        mock_chunk_repo,
        mock_document_repo,
        mock_library_repo,
        mock_index_manager,
        mock_index,
        sample_library,
        sample_document,
    ):
        """Test that create_chunk inserts the vector into the index."""
        # Setup mocks
        mock_document_repo.get_by_id.return_value = sample_document
        mock_library_repo.get_by_id.return_value = sample_library
        mock_index_manager.get_index.return_value = mock_index

        chunk_data = ChunkCreate(content="Test chunk", vector=[0.1] * 384, metadata={})

        # Mock chunk creation
        created_chunk = Chunk.create(
            document_id=sample_document.document_id,
            content=chunk_data.content,
            vector=chunk_data.vector,
            metadata=chunk_data.metadata,
        )
        mock_chunk_repo.create.return_value = created_chunk

        # Create chunk
        result = await chunk_service.create_chunk(sample_document.document_id, chunk_data)

        # Verify index operations
        mock_index_manager.get_index.assert_called_once_with(sample_library.library_id)
        mock_index.insert.assert_called_once_with(created_chunk.chunk_id, created_chunk.vector)

        # Verify chunk was created
        assert result.chunk_id == created_chunk.chunk_id
        assert result.content == "Test chunk"

    @pytest.mark.asyncio
    async def test_update_chunk_with_vector_updates_index(
        self,
        chunk_service,
        mock_chunk_repo,
        mock_document_repo,
        mock_library_repo,
        mock_index_manager,
        mock_index,
        sample_library,
        sample_document,
        sample_chunk,
    ):
        """Test that update_chunk with vector change updates the index."""
        # Setup mocks
        mock_chunk_repo.get_by_id.return_value = sample_chunk
        mock_document_repo.get_by_id.return_value = sample_document
        mock_library_repo.get_by_id.return_value = sample_library
        mock_index_manager.get_index.return_value = mock_index

        # Update with new vector
        new_vector = [0.2] * 384
        update_data = ChunkUpdate(vector=new_vector)

        updated_chunk = Chunk(
            chunk_id=sample_chunk.chunk_id,
            document_id=sample_chunk.document_id,
            content=sample_chunk.content,
            vector=new_vector,
            metadata=sample_chunk.metadata,
            created_at=sample_chunk.created_at,
        )
        mock_chunk_repo.update.return_value = updated_chunk

        # Update chunk
        result = await chunk_service.update_chunk(sample_chunk.chunk_id, update_data)

        # Verify index was updated (delete old + insert new)
        mock_index_manager.get_index.assert_called_once_with(sample_library.library_id)
        mock_index.delete.assert_called_once_with(updated_chunk.chunk_id)
        mock_index.insert.assert_called_once_with(updated_chunk.chunk_id, new_vector)

        # Verify chunk was updated
        assert result.vector == new_vector

    @pytest.mark.asyncio
    async def test_update_chunk_without_vector_no_index_update(
        self,
        chunk_service,
        mock_chunk_repo,
        mock_index_manager,
        mock_index,
        sample_chunk,
    ):
        """Test that update_chunk without vector change doesn't touch the index."""
        # Setup mocks
        mock_chunk_repo.get_by_id.return_value = sample_chunk

        # Update only content (no vector change)
        update_data = ChunkUpdate(content="Updated content")

        updated_chunk = Chunk(
            chunk_id=sample_chunk.chunk_id,
            document_id=sample_chunk.document_id,
            content="Updated content",
            vector=sample_chunk.vector,
            metadata=sample_chunk.metadata,
            created_at=sample_chunk.created_at,
        )
        mock_chunk_repo.update.return_value = updated_chunk

        # Update chunk
        result = await chunk_service.update_chunk(sample_chunk.chunk_id, update_data)

        # Verify index was NOT touched
        mock_index_manager.get_index.assert_not_called()
        mock_index.delete.assert_not_called()
        mock_index.insert.assert_not_called()

        # Verify chunk was updated
        assert result.content == "Updated content"

    @pytest.mark.asyncio
    async def test_delete_chunk_removes_from_index(
        self,
        chunk_service,
        mock_chunk_repo,
        mock_document_repo,
        mock_index_manager,
        mock_index,
        sample_document,
        sample_chunk,
    ):
        """Test that delete_chunk removes the vector from the index."""
        # Setup mocks
        mock_chunk_repo.get_by_id.return_value = sample_chunk
        mock_document_repo.get_by_id.return_value = sample_document
        mock_chunk_repo.delete.return_value = True
        mock_index_manager.get_index.return_value = mock_index

        # Delete chunk
        await chunk_service.delete_chunk(sample_chunk.chunk_id)

        # Verify index operations
        mock_index_manager.get_index.assert_called_once_with(sample_document.library_id)
        mock_index.delete.assert_called_once_with(sample_chunk.chunk_id)

        # Verify chunk was deleted
        mock_chunk_repo.delete.assert_called_once_with(sample_chunk.chunk_id)

    @pytest.mark.asyncio
    async def test_create_chunk_document_not_found(
        self,
        chunk_service,
        mock_document_repo,
    ):
        """Test that create_chunk raises error when document doesn't exist."""
        mock_document_repo.get_by_id.return_value = None

        chunk_data = ChunkCreate(content="Test", vector=[0.1] * 384, metadata={})

        with pytest.raises(ResourceNotFoundError, match="Document"):
            await chunk_service.create_chunk("non-existent-doc", chunk_data)

    @pytest.mark.asyncio
    async def test_delete_chunk_not_found(
        self,
        chunk_service,
        mock_chunk_repo,
    ):
        """Test that delete_chunk raises error when chunk doesn't exist."""
        mock_chunk_repo.get_by_id.return_value = None

        with pytest.raises(ResourceNotFoundError, match="Chunk"):
            await chunk_service.delete_chunk("non-existent-chunk")
