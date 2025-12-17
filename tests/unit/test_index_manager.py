"""Unit tests for IndexManager."""

import pytest

from vectordb.concurrency import LibraryIndex
from vectordb.domain.exceptions import ResourceNotFoundError
from vectordb.domain.models.library import Library
from vectordb.indexing import FlatIndex, HNSWIndex, IVFIndex
from vectordb.services.index_manager import IndexManager


class MockLibraryRepository:
    """Mock library repository for testing."""

    def __init__(self):
        self.libraries = {}

    async def get_by_id(self, library_id: str):
        """Get library by ID."""
        return self.libraries.get(library_id)

    def add_library(self, library: Library):
        """Add a library to the mock repository."""
        self.libraries[library.library_id] = library


@pytest.fixture
def mock_library_repo():
    """Create a mock library repository."""
    return MockLibraryRepository()


@pytest.fixture
def index_manager(mock_library_repo):
    """Create an IndexManager instance with mock repository."""
    return IndexManager(mock_library_repo)


@pytest.fixture
def sample_library():
    """Create a sample library for testing."""
    return Library.create(
        name="test_library",
        description="Test library",
        vector_dimension=384,
        index_type="flat",
    )


class TestIndexManager:
    """Test suite for IndexManager."""

    @pytest.mark.asyncio
    async def test_get_index_creates_new(self, index_manager, mock_library_repo, sample_library):
        """Test that get_index creates a new index on first access."""
        mock_library_repo.add_library(sample_library)

        index = await index_manager.get_index(sample_library.library_id)

        assert index is not None
        assert isinstance(index, LibraryIndex)  # Now returns LibraryIndex wrapper
        assert isinstance(index._index, FlatIndex)  # Check underlying index type
        assert index.dimension() == 384
        assert await index.size() == 0

    @pytest.mark.asyncio
    async def test_get_index_returns_cached(self, index_manager, mock_library_repo, sample_library):
        """Test that get_index returns cached instance on subsequent calls."""
        mock_library_repo.add_library(sample_library)

        # First call creates the index
        index1 = await index_manager.get_index(sample_library.library_id)

        # Second call should return the same instance
        index2 = await index_manager.get_index(sample_library.library_id)

        assert index1 is index2

    @pytest.mark.asyncio
    async def test_get_index_not_found(self, index_manager):
        """Test that get_index raises ResourceNotFoundError for non-existent library."""
        with pytest.raises(ResourceNotFoundError, match="Library"):
            await index_manager.get_index("non-existent-id")

    @pytest.mark.asyncio
    async def test_create_index_for_library_flat(self, index_manager):
        """Test creating a flat index."""
        library = Library.create(
            name="flat_lib", description="Flat index test", vector_dimension=768, index_type="flat"
        )

        index = await index_manager.create_index_for_library(library)

        assert isinstance(index, LibraryIndex)  # Now returns LibraryIndex wrapper
        assert isinstance(index._index, FlatIndex)  # Check underlying index type
        assert index.dimension() == 768

    @pytest.mark.asyncio
    async def test_create_index_for_library_ivf(self, index_manager):
        """Test creating an IVF index with custom config."""
        library = Library.create(
            name="ivf_lib",
            description="IVF index test",
            vector_dimension=768,
            index_type="ivf",
            index_config={"n_clusters": 50},
        )

        index = await index_manager.create_index_for_library(library)

        assert isinstance(index, LibraryIndex)  # Now returns LibraryIndex wrapper
        assert isinstance(index._index, IVFIndex)  # Check underlying index type
        assert index.dimension() == 768

    @pytest.mark.asyncio
    async def test_create_index_for_library_hnsw(self, index_manager):
        """Test creating an HNSW index with custom config."""
        library = Library.create(
            name="hnsw_lib",
            description="HNSW index test",
            vector_dimension=1536,
            index_type="hnsw",
            index_config={"M": 32},
        )

        index = await index_manager.create_index_for_library(library)

        assert isinstance(index, LibraryIndex)  # Now returns LibraryIndex wrapper
        assert isinstance(index._index, HNSWIndex)  # Check underlying index type
        assert index.dimension() == 1536

    @pytest.mark.asyncio
    async def test_remove_index(self, index_manager, sample_library):
        """Test removing an index from cache."""
        # Create index in cache (now needs to be wrapped in LibraryIndex)
        flat_index = FlatIndex(384)
        index_manager._indexes[sample_library.library_id] = LibraryIndex(
            flat_index, library_id=sample_library.library_id
        )

        # Remove it
        removed = await index_manager.remove_index(sample_library.library_id)

        assert removed is True
        assert sample_library.library_id not in index_manager._indexes

    @pytest.mark.asyncio
    async def test_remove_index_not_cached(self, index_manager):
        """Test removing an index that doesn't exist."""
        removed = await index_manager.remove_index("non-existent-id")
        assert removed is False

    @pytest.mark.asyncio
    async def test_rebuild_index(self, index_manager, mock_library_repo, sample_library):
        """Test rebuilding an index."""
        mock_library_repo.add_library(sample_library)

        # Create initial index
        index1 = await index_manager.get_index(sample_library.library_id)

        # Rebuild
        index2 = await index_manager.rebuild_index(sample_library.library_id)

        # Should be different instances
        assert index1 is not index2
        assert isinstance(index2, LibraryIndex)  # Now returns LibraryIndex wrapper
        assert isinstance(index2._index, FlatIndex)  # Check underlying index type
        assert index2.dimension() == 384

    @pytest.mark.asyncio
    async def test_rebuild_index_not_found(self, index_manager):
        """Test rebuilding index for non-existent library."""
        with pytest.raises(ResourceNotFoundError, match="Library"):
            await index_manager.rebuild_index("non-existent-id")

    @pytest.mark.asyncio
    async def test_get_cached_libraries(self, index_manager, mock_library_repo):
        """Test getting list of cached library IDs."""
        # Create multiple libraries
        lib1 = Library.create(
            name="lib1", description="Lib 1", vector_dimension=384, index_type="flat"
        )
        lib2 = Library.create(
            name="lib2", description="Lib 2", vector_dimension=768, index_type="ivf"
        )

        mock_library_repo.add_library(lib1)
        mock_library_repo.add_library(lib2)

        # Load indexes
        await index_manager.get_index(lib1.library_id)
        await index_manager.get_index(lib2.library_id)

        # Check cached
        cached = await index_manager.get_cached_libraries()

        assert len(cached) == 2
        assert lib1.library_id in cached
        assert lib2.library_id in cached

    @pytest.mark.asyncio
    async def test_clear_cache(self, index_manager, mock_library_repo, sample_library):
        """Test clearing all cached indexes."""
        mock_library_repo.add_library(sample_library)

        # Create an index
        await index_manager.get_index(sample_library.library_id)
        assert len(await index_manager.get_cached_libraries()) == 1

        # Clear cache
        count = await index_manager.clear_cache()

        assert count == 1
        assert len(await index_manager.get_cached_libraries()) == 0

    @pytest.mark.asyncio
    async def test_get_index_info_cached(self, index_manager, mock_library_repo, sample_library):
        """Test getting index info for cached index."""
        mock_library_repo.add_library(sample_library)

        # Create index
        await index_manager.get_index(sample_library.library_id)

        # Get info
        info = await index_manager.get_index_info(sample_library.library_id)

        assert info is not None
        assert info["library_id"] == sample_library.library_id
        assert info["size"] == 0
        assert info["dimension"] == 384
        assert info["cached"] is True

    @pytest.mark.asyncio
    async def test_get_index_info_not_cached(self, index_manager):
        """Test getting index info for non-cached index."""
        info = await index_manager.get_index_info("non-existent-id")
        assert info is None

    @pytest.mark.asyncio
    async def test_thread_safety_double_check(
        self, index_manager, mock_library_repo, sample_library
    ):
        """Test that double-check locking works (basic test)."""
        mock_library_repo.add_library(sample_library)

        # This test verifies the double-check pattern doesn't create duplicates
        # In a real concurrent scenario, only one index should be created

        index1 = await index_manager.get_index(sample_library.library_id)
        index2 = await index_manager.get_index(sample_library.library_id)

        assert index1 is index2
        assert len(await index_manager.get_cached_libraries()) == 1
