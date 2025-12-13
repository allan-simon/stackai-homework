"""Tests for FlatIndex implementation."""

import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import FlatIndex


class TestFlatIndexInitialization:
    """Test FlatIndex initialization."""

    def test_valid_initialization(self) -> None:
        """Test creating a flat index with valid dimension."""
        index = FlatIndex(dimension=128)
        assert index.dimension() == 128
        assert index.size() == 0

    def test_invalid_dimension_zero(self) -> None:
        """Test that dimension=0 raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            FlatIndex(dimension=0)

    def test_invalid_dimension_negative(self) -> None:
        """Test that negative dimension raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            FlatIndex(dimension=-1)


class TestFlatIndexInsert:
    """Test FlatIndex insert operations."""

    def test_insert_single_vector(self) -> None:
        """Test inserting a single vector."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0, 3.0]

        index.insert(chunk_id, vector)

        assert index.size() == 1

    def test_insert_multiple_vectors(self) -> None:
        """Test inserting multiple vectors."""
        index = FlatIndex(dimension=3)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        assert index.size() == 3

    def test_insert_wrong_dimension(self) -> None:
        """Test that inserting wrong dimension raises ValueError."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0]  # Wrong dimension

        with pytest.raises(ValueError, match="Vector dimension .* doesn't match"):
            index.insert(chunk_id, vector)

    def test_insert_duplicate_chunk_id(self) -> None:
        """Test that inserting duplicate chunk_id raises ValueError."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 2.0, 3.0]

        index.insert(chunk_id, vector)

        with pytest.raises(ValueError, match="already exists"):
            index.insert(chunk_id, vector)

    def test_insert_zero_vector(self) -> None:
        """Test inserting a zero vector (edge case for normalization)."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [0.0, 0.0, 0.0]

        # Should not raise an error
        index.insert(chunk_id, vector)
        assert index.size() == 1


class TestFlatIndexSearch:
    """Test FlatIndex search operations."""

    def test_search_empty_index(self) -> None:
        """Test searching in an empty index returns empty list."""
        index = FlatIndex(dimension=3)
        query = [1.0, 0.0, 0.0]

        results = index.search(query, k=5)

        assert results == []

    def test_search_single_result(self) -> None:
        """Test searching with k=1."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 0.0, 0.0]

        index.insert(chunk_id, vector)
        results = index.search(query=[1.0, 0.0, 0.0], k=1)

        assert len(results) == 1
        assert results[0][0] == chunk_id
        assert abs(results[0][1] - 1.0) < 1e-6  # Perfect match

    def test_search_cosine_similarity_ordering(self) -> None:
        """Test that results are ordered by cosine similarity."""
        index = FlatIndex(dimension=3)

        # Insert vectors with different similarities to query [1, 0, 0]
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),  # Perfect match: similarity = 1.0
            (ChunkId("chunk-2"), [1.0, 1.0, 0.0]),  # Angle 45°: similarity ≈ 0.707
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),  # Orthogonal: similarity = 0.0
            (ChunkId("chunk-4"), [-1.0, 0.0, 0.0]),  # Opposite: similarity = -1.0
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Search with query [1, 0, 0]
        results = index.search(query=[1.0, 0.0, 0.0], k=4)

        # Check ordering: chunk-1 > chunk-2 > chunk-3 > chunk-4
        assert results[0][0] == ChunkId("chunk-1")
        assert results[1][0] == ChunkId("chunk-2")
        assert results[2][0] == ChunkId("chunk-3")
        assert results[3][0] == ChunkId("chunk-4")

        # Check similarity values
        assert abs(results[0][1] - 1.0) < 1e-6
        assert abs(results[1][1] - 0.707) < 0.01
        assert abs(results[2][1] - 0.0) < 1e-6
        assert abs(results[3][1] - (-1.0)) < 1e-6

    def test_search_k_larger_than_size(self) -> None:
        """Test searching with k > index size."""
        index = FlatIndex(dimension=3)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Ask for k=10 but only 2 vectors exist
        results = index.search(query=[1.0, 0.0, 0.0], k=10)

        assert len(results) == 2

    def test_search_wrong_dimension(self) -> None:
        """Test that searching with wrong dimension raises ValueError."""
        index = FlatIndex(dimension=3)
        index.insert(ChunkId("chunk-1"), [1.0, 0.0, 0.0])

        with pytest.raises(ValueError, match="Query dimension .* doesn't match"):
            index.search(query=[1.0, 0.0], k=1)

    def test_search_normalized_vectors(self) -> None:
        """Test that vectors are properly normalized for cosine similarity."""
        index = FlatIndex(dimension=2)

        # Insert vectors of different magnitudes but same direction
        index.insert(ChunkId("chunk-1"), [1.0, 1.0])  # magnitude = sqrt(2)
        index.insert(ChunkId("chunk-2"), [2.0, 2.0])  # magnitude = 2*sqrt(2)
        index.insert(ChunkId("chunk-3"), [10.0, 10.0])  # magnitude = 10*sqrt(2)

        # All should have same cosine similarity to [1, 1]
        results = index.search(query=[1.0, 1.0], k=3)

        # All similarities should be 1.0 (same direction)
        for _, similarity in results:
            assert abs(similarity - 1.0) < 1e-6


class TestFlatIndexDelete:
    """Test FlatIndex delete operations."""

    def test_delete_existing_vector(self) -> None:
        """Test deleting an existing vector."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        index.insert(chunk_id, [1.0, 0.0, 0.0])

        result = index.delete(chunk_id)

        assert result is True
        assert index.size() == 0

    def test_delete_non_existing_vector(self) -> None:
        """Test deleting a non-existing vector returns False."""
        index = FlatIndex(dimension=3)

        result = index.delete(ChunkId("non-existing"))

        assert result is False

    def test_delete_and_search(self) -> None:
        """Test that deleted vectors don't appear in search results."""
        index = FlatIndex(dimension=3)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Delete chunk-2
        index.delete(ChunkId("chunk-2"))

        # Search should only return chunk-1 and chunk-3
        results = index.search(query=[0.0, 1.0, 0.0], k=3)

        assert len(results) == 2
        chunk_ids = [cid for cid, _ in results]
        assert ChunkId("chunk-2") not in chunk_ids
        assert ChunkId("chunk-1") in chunk_ids
        assert ChunkId("chunk-3") in chunk_ids

    def test_delete_multiple_vectors(self) -> None:
        """Test deleting multiple vectors."""
        index = FlatIndex(dimension=3)
        vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 0.0, 1.0]),
        ]

        for chunk_id, vector in vectors:
            index.insert(chunk_id, vector)

        # Delete all vectors
        for chunk_id, _ in vectors:
            assert index.delete(chunk_id) is True

        assert index.size() == 0

    def test_delete_and_reinsert(self) -> None:
        """Test that we can reinsert after deletion."""
        index = FlatIndex(dimension=3)
        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 0.0, 0.0]

        index.insert(chunk_id, vector)
        index.delete(chunk_id)
        index.insert(chunk_id, vector)  # Should not raise

        assert index.size() == 1


class TestFlatIndexSerialization:
    """Test FlatIndex serialization (get_state/from_state)."""

    def test_serialize_empty_index(self) -> None:
        """Test serializing an empty index."""
        index = FlatIndex(dimension=128)

        state = index.get_state()

        assert state["dimension"] == 128
        assert state["vectors"] == []
        assert state["chunk_ids"] == []

    def test_serialize_and_deserialize(self) -> None:
        """Test round-trip serialization."""
        index = FlatIndex(dimension=3)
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
        restored_index = FlatIndex.from_state(state)

        # Check that restored index has same properties
        assert restored_index.dimension() == index.dimension()
        assert restored_index.size() == index.size()

        # Check that search results are identical
        query = [1.0, 1.0, 1.0]
        original_results = index.search(query, k=3)
        restored_results = restored_index.search(query, k=3)

        assert len(original_results) == len(restored_results)
        for (cid1, sim1), (cid2, sim2) in zip(original_results, restored_results):
            assert cid1 == cid2
            assert abs(sim1 - sim2) < 1e-6

    def test_deserialize_invalid_state_missing_key(self) -> None:
        """Test that deserializing with missing key raises ValueError."""
        invalid_state = {
            "dimension": 3,
            # Missing 'vectors' and 'chunk_ids'
        }

        with pytest.raises(ValueError, match="Missing required state key"):
            FlatIndex.from_state(invalid_state)

    def test_deserialize_invalid_state_wrong_type(self) -> None:
        """Test that deserializing with wrong type raises ValueError."""
        invalid_state = {
            "dimension": "not-a-number",  # Should be int
            "vectors": [],
            "chunk_ids": [],
        }

        with pytest.raises(ValueError, match="Invalid state format"):
            FlatIndex.from_state(invalid_state)

    def test_serialize_preserves_normalization(self) -> None:
        """Test that serialization preserves vector normalization."""
        index = FlatIndex(dimension=2)
        # Insert vector with magnitude != 1
        index.insert(ChunkId("chunk-1"), [3.0, 4.0])  # magnitude = 5

        state = index.get_state()
        restored_index = FlatIndex.from_state(state)

        # Search with both indexes should give same results
        query = [1.0, 0.0]
        original_results = index.search(query, k=1)
        restored_results = restored_index.search(query, k=1)

        assert abs(original_results[0][1] - restored_results[0][1]) < 1e-6


class TestFlatIndexMetadata:
    """Test FlatIndex metadata methods."""

    def test_size_empty(self) -> None:
        """Test size of empty index."""
        index = FlatIndex(dimension=3)
        assert index.size() == 0

    def test_size_after_inserts(self) -> None:
        """Test size after multiple inserts."""
        index = FlatIndex(dimension=3)
        for i in range(10):
            index.insert(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0])

        assert index.size() == 10

    def test_size_after_deletes(self) -> None:
        """Test size after deletions."""
        index = FlatIndex(dimension=3)
        for i in range(10):
            index.insert(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0])

        # Delete 3 vectors
        index.delete(ChunkId("chunk-0"))
        index.delete(ChunkId("chunk-5"))
        index.delete(ChunkId("chunk-9"))

        assert index.size() == 7

    def test_dimension(self) -> None:
        """Test dimension method."""
        index = FlatIndex(dimension=512)
        assert index.dimension() == 512


class TestFlatIndexEdgeCases:
    """Test edge cases and corner scenarios."""

    def test_search_with_zero_query_vector(self) -> None:
        """Test searching with a zero vector query."""
        index = FlatIndex(dimension=3)
        index.insert(ChunkId("chunk-1"), [1.0, 0.0, 0.0])
        index.insert(ChunkId("chunk-2"), [0.0, 1.0, 0.0])

        # Zero vector query
        results = index.search(query=[0.0, 0.0, 0.0], k=2)

        # Should still return results (all similarities will be 0)
        assert len(results) == 2

    def test_large_dimension(self) -> None:
        """Test with realistic embedding dimension (e.g., 1536 for OpenAI)."""
        dimension = 1536
        index = FlatIndex(dimension=dimension)

        # Create random vector
        vector = [float(i % 10) for i in range(dimension)]
        index.insert(ChunkId("chunk-1"), vector)

        # Search should work
        results = index.search(query=vector, k=1)
        assert len(results) == 1
        assert results[0][0] == ChunkId("chunk-1")

    def test_many_vectors(self) -> None:
        """Test with many vectors to ensure performance is reasonable."""
        index = FlatIndex(dimension=128)

        # Insert 1000 vectors
        n_vectors = 1000
        for i in range(n_vectors):
            vector = [float((i * j) % 10) for j in range(128)]
            index.insert(ChunkId(f"chunk-{i}"), vector)

        assert index.size() == n_vectors

        # Search should work
        query = [1.0] * 128
        results = index.search(query, k=10)
        assert len(results) == 10
