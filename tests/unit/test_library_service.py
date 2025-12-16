"""Unit tests for LibraryService."""

from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from vectordb.domain.exceptions import (
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
)
from vectordb.domain.models.library import Library
from vectordb.domain.schemas.library import LibraryCreate, LibraryUpdate
from vectordb.domain.types import LibraryId
from vectordb.services.library_service import LibraryService


@pytest.fixture
def mock_repository():
    """Create a mock repository for testing."""
    return AsyncMock()


@pytest.fixture
def library_service(mock_repository):
    """Create a LibraryService with mock repository (single-node mode, no Raft)."""
    return LibraryService(mock_repository, write_coordinator=None)


@pytest.fixture
def sample_library():
    """Create a sample library for testing."""
    return Library(
        library_id=LibraryId("019383e4-a7f2-7000-8000-123456789abc"),
        name="test-library",
        description="Test library description",
        vector_dimension=768,
        index_type="flat",
        index_config={},
        metadata={"test": "value"},
        document_count=0,
        chunk_count=0,
        created_at=datetime(2024, 1, 1, 12, 0, 0),
    )


async def test_create_library_success(library_service, mock_repository, sample_library):
    """Test successful library creation."""
    # Arrange
    create_data = LibraryCreate(
        name="test-library",
        description="Test library description",
        vector_dimension=768,
        index_type="flat",
        index_config={},
        metadata={"test": "value"},
    )

    mock_repository.get_by_name.return_value = None  # No existing library
    mock_repository.create.return_value = sample_library

    # Act
    result = await library_service.create_library(create_data)

    # Assert
    assert result.name == "test-library"
    assert result.vector_dimension == 768
    assert result.index_type == "flat"
    mock_repository.get_by_name.assert_called_once_with("test-library")
    mock_repository.create.assert_called_once()


async def test_create_library_duplicate_name(library_service, mock_repository, sample_library):
    """Test that creating a library with duplicate name raises error."""
    # Arrange
    create_data = LibraryCreate(
        name="test-library",
        description="Test library description",
        vector_dimension=768,
    )

    mock_repository.get_by_name.return_value = sample_library  # Existing library

    # Act & Assert
    with pytest.raises(ResourceAlreadyExistsError) as exc_info:
        await library_service.create_library(create_data)

    assert exc_info.value.resource_type == "Library"
    assert exc_info.value.identifier == "test-library"
    mock_repository.create.assert_not_called()


async def test_create_library_invalid_index_type(library_service, mock_repository):
    """Test that invalid index type is caught by Pydantic validation."""
    # Note: This test verifies that Pydantic schema validation catches invalid index types
    # before they reach the service layer, which is the correct behavior.
    from pydantic import ValidationError as PydanticValidationError

    # Act & Assert
    with pytest.raises(PydanticValidationError) as exc_info:
        LibraryCreate(
            name="test-library",
            description="Test library description",
            vector_dimension=768,
            index_type="invalid_type",
        )

    # Verify the error is about index_type
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("index_type",)
    assert errors[0]["type"] == "string_pattern_mismatch"


async def test_create_library_invalid_dimension(library_service, mock_repository):
    """Test that invalid vector dimension is caught by Pydantic validation."""
    # Note: This test verifies that Pydantic schema validation catches invalid dimensions
    # before they reach the service layer, which is the correct behavior.
    from pydantic import ValidationError as PydanticValidationError

    # Act & Assert
    with pytest.raises(PydanticValidationError) as exc_info:
        LibraryCreate(
            name="test-library",
            description="Test library description",
            vector_dimension=0,  # Invalid: must be positive
        )

    # Verify the error is about vector_dimension
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("vector_dimension",)
    assert errors[0]["type"] == "greater_than"


async def test_get_library_success(library_service, mock_repository, sample_library):
    """Test successful library retrieval."""
    # Arrange
    library_id = "019383e4-a7f2-7000-8000-123456789abc"
    mock_repository.get_by_id.return_value = sample_library

    # Act
    result = await library_service.get_library(library_id)

    # Assert
    assert result.library_id == library_id
    assert result.name == "test-library"
    mock_repository.get_by_id.assert_called_once_with(library_id)


async def test_get_library_not_found(library_service, mock_repository):
    """Test that getting non-existent library raises error."""
    # Arrange
    library_id = "non-existent-id"
    mock_repository.get_by_id.return_value = None

    # Act & Assert
    with pytest.raises(ResourceNotFoundError) as exc_info:
        await library_service.get_library(library_id)

    assert exc_info.value.resource_type == "Library"
    assert exc_info.value.resource_id == library_id


async def test_list_libraries(library_service, mock_repository, sample_library):
    """Test listing all libraries."""
    # Arrange
    library2 = Library(
        library_id=LibraryId("019383e4-a7f2-7000-8000-999999999999"),
        name="another-library",
        description="Another library",
        vector_dimension=384,
        index_type="hnsw",
        index_config={"M": 16},
        metadata={},
        document_count=5,
        chunk_count=25,
        created_at=datetime(2024, 1, 2, 12, 0, 0),
    )
    mock_repository.count_all.return_value = 2
    mock_repository.list_all.return_value = [sample_library, library2]

    # Act
    result = await library_service.list_libraries(page=1, page_size=100)

    # Assert
    assert len(result.data) == 2
    assert result.data[0].name == "test-library"
    assert result.data[1].name == "another-library"
    assert result.pagination.page == 1
    assert result.pagination.page_size == 100
    assert result.pagination.total_items == 2
    assert result.pagination.total_pages == 1
    mock_repository.count_all.assert_called_once()
    mock_repository.list_all.assert_called_once_with(limit=100, offset=0)


async def test_update_library_success(library_service, mock_repository, sample_library):
    """Test successful library update."""
    # Arrange
    library_id = "019383e4-a7f2-7000-8000-123456789abc"
    update_data = LibraryUpdate(
        name="updated-library",
        description="Updated description",
        metadata={"updated": True},
    )

    mock_repository.get_by_id.return_value = sample_library
    mock_repository.get_by_name.return_value = None  # No conflict
    mock_repository.update.return_value = sample_library

    # Act
    result = await library_service.update_library(library_id, update_data)

    # Assert
    assert result.library_id == library_id
    mock_repository.get_by_id.assert_called_once_with(library_id)
    mock_repository.update.assert_called_once()


async def test_update_library_not_found(library_service, mock_repository):
    """Test that updating non-existent library raises error."""
    # Arrange
    library_id = "non-existent-id"
    update_data = LibraryUpdate(name="updated-library")

    mock_repository.get_by_id.return_value = None

    # Act & Assert
    with pytest.raises(ResourceNotFoundError) as exc_info:
        await library_service.update_library(library_id, update_data)

    assert exc_info.value.resource_type == "Library"
    assert exc_info.value.resource_id == library_id
    mock_repository.update.assert_not_called()


async def test_update_library_name_conflict(library_service, mock_repository, sample_library):
    """Test that updating to existing name raises error."""
    # Arrange
    library_id = "019383e4-a7f2-7000-8000-123456789abc"
    update_data = LibraryUpdate(name="another-library")

    # Mock: current library exists
    mock_repository.get_by_id.return_value = sample_library

    # Mock: another library with the new name already exists
    conflicting_library = Library(
        library_id=LibraryId("different-id"),
        name="another-library",
        description="Another library",
        vector_dimension=768,
        index_type="flat",
        index_config={},
        metadata={},
        document_count=0,
        chunk_count=0,
        created_at=datetime(2024, 1, 2, 12, 0, 0),
    )
    mock_repository.get_by_name.return_value = conflicting_library

    # Act & Assert
    with pytest.raises(ResourceAlreadyExistsError) as exc_info:
        await library_service.update_library(library_id, update_data)

    assert exc_info.value.resource_type == "Library"
    assert exc_info.value.identifier == "another-library"
    mock_repository.update.assert_not_called()


async def test_delete_library_success(library_service, mock_repository):
    """Test successful library deletion."""
    # Arrange
    library_id = "019383e4-a7f2-7000-8000-123456789abc"
    mock_repository.delete.return_value = True

    # Act
    await library_service.delete_library(library_id)

    # Assert
    mock_repository.delete.assert_called_once_with(library_id)


async def test_delete_library_not_found(library_service, mock_repository):
    """Test that deleting non-existent library raises error."""
    # Arrange
    library_id = "non-existent-id"
    mock_repository.delete.return_value = False

    # Act & Assert
    with pytest.raises(ResourceNotFoundError) as exc_info:
        await library_service.delete_library(library_id)

    assert exc_info.value.resource_type == "Library"
    assert exc_info.value.resource_id == library_id
