"""Unit tests for index factory."""

import pytest

from vectordb.indexing import FlatIndex, HNSWIndex, IVFIndex, VectorIndex, create_index


class TestCreateIndex:
    """Test suite for the create_index factory function."""

    def test_create_flat_index(self) -> None:
        """Test creating a flat index."""
        index = create_index("flat", dimension=384)

        assert isinstance(index, FlatIndex)
        assert isinstance(index, VectorIndex)
        assert index.dimension() == 384
        assert index.size() == 0

    def test_create_ivf_index_with_defaults(self) -> None:
        """Test creating an IVF index with default parameters."""
        index = create_index("ivf", dimension=768)

        assert isinstance(index, IVFIndex)
        assert isinstance(index, VectorIndex)
        assert index.dimension() == 768
        assert index.size() == 0

    def test_create_ivf_index_with_custom_config(self) -> None:
        """Test creating an IVF index with custom configuration."""
        config = {
            "n_clusters": 50,
            "max_iterations": 30,
            "tolerance": 1e-5,
        }
        index = create_index("ivf", dimension=768, config=config)

        assert isinstance(index, IVFIndex)
        assert index.dimension() == 768

    def test_create_hnsw_index_with_defaults(self) -> None:
        """Test creating an HNSW index with default parameters."""
        index = create_index("hnsw", dimension=1536)

        assert isinstance(index, HNSWIndex)
        assert isinstance(index, VectorIndex)
        assert index.dimension() == 1536
        assert index.size() == 0

    def test_create_hnsw_index_with_custom_config(self) -> None:
        """Test creating an HNSW index with custom configuration."""
        config = {
            "M": 32,
            "ef_construction": 400,
            "ef_search": 100,
        }
        index = create_index("hnsw", dimension=1536, config=config)

        assert isinstance(index, HNSWIndex)
        assert index.dimension() == 1536

    def test_create_index_with_invalid_type(self) -> None:
        """Test that creating an index with invalid type raises ValueError."""
        with pytest.raises(ValueError, match="Unsupported index type"):
            create_index("invalid_type", dimension=768)

    def test_create_index_with_invalid_dimension(self) -> None:
        """Test that creating an index with invalid dimension raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            create_index("flat", dimension=0)

        with pytest.raises(ValueError, match="Dimension must be positive"):
            create_index("flat", dimension=-10)

    def test_create_index_with_none_config(self) -> None:
        """Test that None config is handled gracefully."""
        index = create_index("flat", dimension=384, config=None)

        assert isinstance(index, FlatIndex)
        assert index.dimension() == 384

    def test_create_index_with_empty_config(self) -> None:
        """Test that empty config uses defaults."""
        index = create_index("ivf", dimension=768, config={})

        assert isinstance(index, IVFIndex)
        assert index.dimension() == 768

    def test_all_index_types(self) -> None:
        """Test that all supported index types can be created."""
        dimension = 512
        index_types = ["flat", "ivf", "hnsw"]

        for index_type in index_types:
            index = create_index(index_type, dimension=dimension)
            assert isinstance(index, VectorIndex)
            assert index.dimension() == dimension
            assert index.size() == 0
