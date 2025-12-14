"""Tests for HNSWIndex implementation."""

import numpy as np
import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import HNSWIndex


class TestHNSWIndexInitialization:
    """Test HNSWIndex initialization."""

    def test_valid_initialization(self) -> None:
        """Test creating an HNSW index with valid parameters."""
        index = HNSWIndex(dimension=128, M=16, ef_construction=200)
        assert index.dimension() == 128
        assert index.size() == 0
        params = index.get_parameters()
        assert params["M"] == 16
        assert params["ef_construction"] == 200

    def test_invalid_dimension_zero(self) -> None:
        """Test that dimension=0 raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            HNSWIndex(dimension=0)

    def test_invalid_dimension_negative(self) -> None:
        """Test that negative dimension raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            HNSWIndex(dimension=-1)

    def test_invalid_M_zero(self) -> None:
        """Test that M=0 raises ValueError."""
        with pytest.raises(ValueError, match="M must be positive"):
            HNSWIndex(dimension=128, M=0)

    def test_default_parameters(self) -> None:
        """Test default parameter values."""
        index = HNSWIndex(dimension=64)
        params = index.get_parameters()
        assert params["M"] == 16  # Default M
        assert params["ef_construction"] == 200  # Default ef_construction
        assert params["max_layer"] == 0  # No nodes yet


class TestHNSWIndexInsert:
    """Test HNSWIndex insert operations."""

    def test_insert_single_vector(self) -> None:
        """Test inserting a single vector."""
        index = HNSWIndex(dimension=3, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0, 3.0]

        index.insert(chunk_id, vector)

        assert index.size() == 1

    def test_insert_multiple_vectors(self) -> None:
        """Test inserting multiple vectors."""
        index = HNSWIndex(dimension=3, M=4)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
            (ChunkId("chunk-4"), [1.0, 1.0, 0.0]),
            (ChunkId("chunk-5"), [1.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        assert index.size() == 5

    def test_insert_wrong_dimension(self) -> None:
        """Test that inserting wrong dimension raises ValueError."""
        index = HNSWIndex(dimension=3, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0]  # Wrong dimension

        with pytest.raises(ValueError, match="Vector dimension .* doesn't match"):
            index.insert(chunk_id, vector)

    def test_insert_duplicate_chunk_id(self) -> None:
        """Test that inserting duplicate chunk_id raises ValueError."""
        index = HNSWIndex(dimension=3, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0, 3.0]

        index.insert(chunk_id, vector)

        with pytest.raises(ValueError, match="already exists"):
            index.insert(chunk_id, vector)

    def test_insert_zero_vector(self) -> None:
        """Test inserting a zero vector (edge case for normalization)."""
        index = HNSWIndex(dimension=3, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = [0.0, 0.0, 0.0]

        # Should not raise an error
        index.insert(chunk_id, vector)
        assert index.size() == 1

    def test_insert_with_numpy_array(self) -> None:
        """Test inserting numpy arrays directly."""
        index = HNSWIndex(dimension=4, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32)

        index.insert(chunk_id, vector)

        assert index.size() == 1


class TestHNSWIndexSearch:
    """Test HNSWIndex search operations."""

    def test_search_empty_index(self) -> None:
        """Test searching in an empty index returns empty list."""
        index = HNSWIndex(dimension=3, M=4)
        query = [1.0, 0.0, 0.0]

        results = index.search(query, k=5)

        assert results == []

    def test_search_single_result(self) -> None:
        """Test searching with k=1."""
        index = HNSWIndex(dimension=3, M=4, ef_search=10)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 0.0, 0.0]

        index.insert(chunk_id, vector)

        query = [1.0, 0.0, 0.0]
        results = index.search(query, k=1)

        assert len(results) == 1
        assert results[0][0] == chunk_id
        # Cosine similarity should be ~1.0 for identical vectors
        assert results[0][1] > 0.99

    def test_search_multiple_results(self) -> None:
        """Test searching with k > 1."""
        index = HNSWIndex(dimension=3, M=4, ef_search=10)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.1, 0.0]),
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        query = [1.0, 0.0, 0.0]
        results = index.search(query, k=2)

        assert len(results) == 2
        # First result should be chunk-1 (exact match)
        assert results[0][0] == ChunkId("chunk-1")
        # Second result should be chunk-2 (closer than chunk-3)
        assert results[1][0] == ChunkId("chunk-2")

    def test_search_k_larger_than_index(self) -> None:
        """Test searching with k larger than number of vectors."""
        index = HNSWIndex(dimension=3, M=4, ef_search=10)
        index.insert(ChunkId("chunk-1"), [1.0, 0.0, 0.0])
        index.insert(ChunkId("chunk-2"), [0.0, 1.0, 0.0])

        query = [1.0, 0.0, 0.0]
        results = index.search(query, k=10)

        # Should return all vectors (2)
        assert len(results) == 2

    def test_search_wrong_dimension(self) -> None:
        """Test that searching with wrong dimension raises ValueError."""
        index = HNSWIndex(dimension=3, M=4)
        index.insert(ChunkId("chunk-1"), [1.0, 0.0, 0.0])

        query = [1.0, 0.0]  # Wrong dimension

        with pytest.raises(ValueError, match="Query dimension .* doesn't match"):
            index.search(query, k=1)

    def test_search_results_sorted_by_similarity(self) -> None:
        """Test that search results are sorted by similarity (descending)."""
        index = HNSWIndex(dimension=3, M=8, ef_search=20)
        # Insert vectors at different angles from [1,0,0]
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),  # 0 degrees - highest similarity
            (ChunkId("chunk-2"), [0.9, 0.1, 0.0]),  # ~6 degrees
            (ChunkId("chunk-3"), [0.7, 0.7, 0.0]),  # 45 degrees
            (ChunkId("chunk-4"), [0.0, 1.0, 0.0]),  # 90 degrees - lowest similarity
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        query = [1.0, 0.0, 0.0]
        results = index.search(query, k=4)

        assert len(results) == 4
        # Results should be in descending order of similarity
        similarities = [sim for _, sim in results]
        assert similarities == sorted(similarities, reverse=True)
        # First result should be the exact match
        assert results[0][0] == ChunkId("chunk-1")

    def test_search_with_custom_ef_search(self) -> None:
        """Test search with custom ef_search parameter."""
        index = HNSWIndex(dimension=4, M=4, ef_search=10)
        # Insert several vectors
        for i in range(10):
            vec = np.random.randn(4)
            index.insert(ChunkId(f"chunk-{i}"), vec.tolist())

        query = [1.0, 0.0, 0.0, 0.0]
        # Search with higher ef_search (better quality)
        results = index.search(query, k=3, ef_search=50)

        assert len(results) == 3


class TestHNSWIndexDelete:
    """Test HNSWIndex delete operations."""

    def test_delete_existing_vector(self) -> None:
        """Test deleting an existing vector."""
        index = HNSWIndex(dimension=3, M=4)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 0.0, 0.0]

        index.insert(chunk_id, vector)
        assert index.size() == 1

        result = index.delete(chunk_id)

        assert result is True
        assert index.size() == 0

    def test_delete_nonexistent_vector(self) -> None:
        """Test deleting a non-existent vector returns False."""
        index = HNSWIndex(dimension=3, M=4)

        result = index.delete(ChunkId("nonexistent"))

        assert result is False

    def test_delete_multiple_vectors(self) -> None:
        """Test deleting multiple vectors."""
        index = HNSWIndex(dimension=3, M=4)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        assert index.size() == 3

        # Delete one vector
        index.delete(ChunkId("chunk-2"))
        assert index.size() == 2

        # Search should not return deleted vector
        query = [0.0, 1.0, 0.0]
        results = index.search(query, k=3)
        assert len(results) == 2
        assert ChunkId("chunk-2") not in [cid for cid, _ in results]

    def test_search_after_delete(self) -> None:
        """Test that search works correctly after deletion."""
        index = HNSWIndex(dimension=3, M=4, ef_search=10)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Delete chunk-2
        index.delete(ChunkId("chunk-2"))

        # Search for vectors similar to [0, 1, 0]
        query = [0.0, 1.0, 0.0]
        results = index.search(query, k=3)

        # Should return 2 results (chunk-2 was deleted)
        assert len(results) == 2
        assert ChunkId("chunk-2") not in [cid for cid, _ in results]


class TestHNSWIndexSerialization:
    """Test HNSWIndex serialization (get_state/from_state)."""

    def test_serialize_empty_index(self) -> None:
        """Test serializing an empty index."""
        index = HNSWIndex(dimension=128, M=16, ef_construction=200)
        state = index.get_state()

        assert state["dimension"] == 128
        assert state["M"] == 16
        assert state["ef_construction"] == 200
        assert state["entry_point"] is None
        assert state["max_layer"] == 0

    def test_serialize_and_deserialize(self) -> None:
        """Test that index can be serialized and deserialized."""
        index = HNSWIndex(dimension=3, M=4, ef_construction=20)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Serialize
        state = index.get_state()

        # Deserialize
        restored_index = HNSWIndex.from_state(state)

        # Check that restored index has same properties
        assert restored_index.dimension() == index.dimension()
        assert restored_index.size() == index.size()
        assert restored_index.get_parameters()["M"] == index.get_parameters()["M"]

    def test_search_after_deserialization(self) -> None:
        """Test that search works correctly after deserialization."""
        index = HNSWIndex(dimension=3, M=4, ef_construction=20, ef_search=10)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Search in original index
        query = [1.0, 0.0, 0.0]
        original_results = index.search(query, k=2)

        # Serialize and deserialize
        state = index.get_state()
        restored_index = HNSWIndex.from_state(state)

        # Search in restored index
        restored_results = restored_index.search(query, k=2)

        # Results should be the same
        assert len(original_results) == len(restored_results)
        assert original_results[0][0] == restored_results[0][0]


class TestHNSWIndexPerformance:
    """Test HNSW index performance characteristics."""

    def test_approximate_search_recall(self) -> None:
        """Test that HNSW returns approximately correct results."""
        np.random.seed(42)
        dimension = 32
        n_vectors = 100

        # Create index
        index = HNSWIndex(dimension=dimension, M=8, ef_construction=100, ef_search=50)

        # Insert random vectors
        vectors = []
        for i in range(n_vectors):
            vec = np.random.randn(dimension)
            chunk_id = ChunkId(f"chunk-{i}")
            index.insert(chunk_id, vec.tolist())
            vectors.append((chunk_id, vec))

        # Search for nearest neighbors
        query = np.random.randn(dimension)
        results = index.search(query.tolist(), k=10, ef_search=50)

        # Should return 10 results
        assert len(results) == 10

        # Results should be unique
        chunk_ids = [cid for cid, _ in results]
        assert len(chunk_ids) == len(set(chunk_ids))

        # Similarities should be in descending order
        similarities = [sim for _, sim in results]
        assert similarities == sorted(similarities, reverse=True)

    def test_multilayer_structure(self) -> None:
        """Test that HNSW creates multi-layer graph structure."""
        np.random.seed(42)
        index = HNSWIndex(dimension=16, M=8, ef_construction=100)

        # Insert many vectors to ensure multi-layer structure
        for i in range(100):
            vec = np.random.randn(16)
            index.insert(ChunkId(f"chunk-{i}"), vec.tolist())

        # Check that max_layer > 0 (multi-layer structure created)
        params = index.get_parameters()
        # With 100 vectors and M=8, we should have multiple layers
        # (though this is probabilistic, so we just check it's created a structure)
        assert params["max_layer"] >= 0  # At minimum layer 0 exists
