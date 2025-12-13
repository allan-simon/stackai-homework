"""Tests for IVFIndex implementation."""

import pytest

from vectordb.domain.types import ChunkId
from vectordb.indexing import IVFIndex


class TestIVFIndexInitialization:
    """Test IVFIndex initialization."""

    def test_valid_initialization(self) -> None:
        """Test creating an IVF index with valid parameters."""
        index = IVFIndex(dimension=128, n_clusters=10)
        assert index.dimension() == 128
        assert index.size() == 0
        assert index.is_trained() is False
        assert index.get_n_clusters() == 10

    def test_initialization_with_custom_params(self) -> None:
        """Test initialization with custom k-means parameters."""
        index = IVFIndex(dimension=64, n_clusters=20, max_iterations=50, tolerance=1e-5)
        assert index.dimension() == 64
        assert index.get_n_clusters() == 20

    def test_invalid_dimension_zero(self) -> None:
        """Test that dimension=0 raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            IVFIndex(dimension=0, n_clusters=10)

    def test_invalid_dimension_negative(self) -> None:
        """Test that negative dimension raises ValueError."""
        with pytest.raises(ValueError, match="Dimension must be positive"):
            IVFIndex(dimension=-1, n_clusters=10)

    def test_invalid_n_clusters_zero(self) -> None:
        """Test that n_clusters=0 raises ValueError."""
        with pytest.raises(ValueError, match="n_clusters must be positive"):
            IVFIndex(dimension=128, n_clusters=0)

    def test_invalid_n_clusters_negative(self) -> None:
        """Test that negative n_clusters raises ValueError."""
        with pytest.raises(ValueError, match="n_clusters must be positive"):
            IVFIndex(dimension=128, n_clusters=-5)


class TestIVFIndexTraining:
    """Test IVF index training."""

    def test_train_with_sufficient_vectors(self) -> None:
        """Test training with enough vectors for clustering."""
        index = IVFIndex(dimension=3, n_clusters=3)

        # Create training data (9 vectors for 3 clusters)
        training_vectors = [
            (ChunkId(f"chunk-{i}"), [float(i % 3), float(i // 3), 1.0]) for i in range(9)
        ]

        index.train(training_vectors)

        assert index.is_trained() is True
        assert index.size() == 9

    def test_train_with_fewer_vectors_than_clusters(self) -> None:
        """Test training with fewer vectors than clusters."""
        index = IVFIndex(dimension=3, n_clusters=10)

        # Only 5 training vectors but 10 clusters requested
        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(5)]

        index.train(training_vectors)

        # Should adapt to use only 5 clusters
        assert index.is_trained() is True
        assert index.size() == 5

    def test_train_with_empty_vectors(self) -> None:
        """Test that training with empty list raises ValueError."""
        index = IVFIndex(dimension=3, n_clusters=3)

        with pytest.raises(ValueError, match="Cannot train with empty"):
            index.train([])

    def test_train_with_wrong_dimension(self) -> None:
        """Test that training with wrong dimension raises ValueError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 2.0]),  # Wrong dimension (2 instead of 3)
            (ChunkId("chunk-2"), [3.0, 4.0]),
        ]

        with pytest.raises(ValueError, match="doesn't match index dimension"):
            index.train(training_vectors)

    def test_train_creates_clusters(self) -> None:
        """Test that training creates distinct clusters."""
        index = IVFIndex(dimension=2, n_clusters=2)

        # Create two distinct groups of vectors
        training_vectors = [
            # Group 1: around [1, 0]
            (ChunkId("chunk-1"), [1.0, 0.1]),
            (ChunkId("chunk-2"), [0.9, 0.0]),
            (ChunkId("chunk-3"), [1.1, -0.1]),
            # Group 2: around [0, 1]
            (ChunkId("chunk-4"), [0.0, 1.0]),
            (ChunkId("chunk-5"), [0.1, 0.9]),
            (ChunkId("chunk-6"), [-0.1, 1.1]),
        ]

        index.train(training_vectors)

        # After training, vectors should be distributed across clusters
        assert index.is_trained() is True
        assert index.size() == 6


class TestIVFIndexInsert:
    """Test IVF index insert operations."""

    def test_insert_after_training(self) -> None:
        """Test inserting vectors after training."""
        index = IVFIndex(dimension=3, n_clusters=2)

        # Train first
        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(4)]
        index.train(training_vectors)

        # Insert new vector
        new_chunk = ChunkId("new-chunk")
        new_vector = [5.0, 0.0, 0.0]
        index.insert(new_chunk, new_vector)

        assert index.size() == 5

    def test_insert_before_training_fails(self) -> None:
        """Test that inserting before training raises RuntimeError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        with pytest.raises(RuntimeError, match="must be trained before insertion"):
            index.insert(ChunkId("chunk-1"), [1.0, 0.0, 0.0])

    def test_insert_wrong_dimension(self) -> None:
        """Test that inserting wrong dimension raises ValueError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        # Train first
        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(4)]
        index.train(training_vectors)

        # Try to insert vector with wrong dimension
        with pytest.raises(ValueError, match="doesn't match index dimension"):
            index.insert(ChunkId("new-chunk"), [1.0, 2.0])  # Wrong dimension

    def test_insert_duplicate_chunk_id(self) -> None:
        """Test that inserting duplicate chunk_id raises ValueError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        # Train with a vector
        chunk_id = ChunkId("chunk-1")
        training_vectors = [(chunk_id, [1.0, 0.0, 0.0])]
        index.train(training_vectors)

        # Try to insert same chunk_id again
        with pytest.raises(ValueError, match="already exists"):
            index.insert(chunk_id, [2.0, 0.0, 0.0])


class TestIVFIndexSearch:
    """Test IVF index search operations."""

    def test_search_before_training_fails(self) -> None:
        """Test that searching before training raises RuntimeError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        with pytest.raises(RuntimeError, match="must be trained before search"):
            index.search(query=[1.0, 0.0, 0.0], k=1)

    def test_search_empty_index(self) -> None:
        """Test searching in a trained but empty index (edge case)."""
        index = IVFIndex(dimension=3, n_clusters=2)

        # Train with vectors but then manually clear (unusual but possible)
        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(4)]
        index.train(training_vectors)

        # Delete all vectors
        for i in range(4):
            index.delete(ChunkId(f"chunk-{i}"))

        # Search should return empty
        results = index.search(query=[1.0, 0.0, 0.0], k=5)
        assert results == []

    def test_search_single_cluster(self) -> None:
        """Test searching with nprobe=1 (single cluster)."""
        index = IVFIndex(dimension=3, n_clusters=3)

        # Train with distinct groups
        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.1, 0.0]),
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-4"), [0.1, 0.9, 0.0]),
            (ChunkId("chunk-5"), [0.0, 0.0, 1.0]),
            (ChunkId("chunk-6"), [0.0, 0.1, 0.9]),
        ]
        index.train(training_vectors)

        # Search with nprobe=1 (only nearest cluster)
        results = index.search(query=[1.0, 0.0, 0.0], k=2, nprobe=1)

        # Should find vectors from cluster near [1, 0, 0]
        assert len(results) <= 2
        assert all(cid in [ChunkId("chunk-1"), ChunkId("chunk-2")] for cid, _ in results)

    def test_search_multiple_clusters(self) -> None:
        """Test searching with nprobe > 1."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-4"), [0.0, 0.9, 0.0]),
        ]
        index.train(training_vectors)

        # Search with nprobe=2 (all clusters)
        results = index.search(query=[1.0, 0.0, 0.0], k=4, nprobe=2)

        # Should find all 4 vectors
        assert len(results) == 4

    def test_search_ordering_by_similarity(self) -> None:
        """Test that results are ordered by cosine similarity."""
        index = IVFIndex(dimension=3, n_clusters=2)

        # Create vectors with different similarities to [1, 0, 0]
        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),  # Perfect match
            (ChunkId("chunk-2"), [1.0, 1.0, 0.0]),  # Angle 45°
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),  # Orthogonal
            (ChunkId("chunk-4"), [1.0, 0.5, 0.0]),  # In between
        ]
        index.train(training_vectors)

        # Search with high nprobe to ensure we check all clusters
        results = index.search(query=[1.0, 0.0, 0.0], k=4, nprobe=2)

        # Results should be ordered by similarity (descending)
        assert results[0][0] == ChunkId("chunk-1")  # Highest similarity
        assert results[0][1] > results[1][1]  # Similarities decreasing
        assert results[1][1] > results[2][1]

    def test_search_k_larger_than_size(self) -> None:
        """Test searching with k > index size."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        # Ask for k=10 but only 2 vectors exist
        results = index.search(query=[1.0, 0.0, 0.0], k=10, nprobe=2)

        assert len(results) == 2

    def test_search_wrong_dimension(self) -> None:
        """Test that searching with wrong dimension raises ValueError."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [(ChunkId("chunk-1"), [1.0, 0.0, 0.0])]
        index.train(training_vectors)

        with pytest.raises(ValueError, match="doesn't match index dimension"):
            index.search(query=[1.0, 0.0], k=1)

    def test_search_with_different_nprobe_values(self) -> None:
        """Test that higher nprobe values find more candidates."""
        index = IVFIndex(dimension=2, n_clusters=3)

        # Create 3 distinct clusters
        training_vectors = [
            # Cluster 1: around [1, 0]
            (ChunkId("chunk-1"), [1.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.1]),
            # Cluster 2: around [0, 1]
            (ChunkId("chunk-3"), [0.0, 1.0]),
            (ChunkId("chunk-4"), [0.1, 0.9]),
            # Cluster 3: around [-1, 0]
            (ChunkId("chunk-5"), [-1.0, 0.0]),
            (ChunkId("chunk-6"), [-0.9, 0.1]),
        ]
        index.train(training_vectors)

        # Search with nprobe=1 should find fewer results
        results_nprobe1 = index.search(query=[1.0, 0.0], k=6, nprobe=1)

        # Search with nprobe=3 should find all vectors
        results_nprobe3 = index.search(query=[1.0, 0.0], k=6, nprobe=3)

        assert len(results_nprobe1) <= len(results_nprobe3)


class TestIVFIndexDelete:
    """Test IVF index delete operations."""

    def test_delete_existing_vector(self) -> None:
        """Test deleting an existing vector."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        result = index.delete(ChunkId("chunk-1"))

        assert result is True
        assert index.size() == 1

    def test_delete_non_existing_vector(self) -> None:
        """Test deleting a non-existing vector returns False."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [(ChunkId("chunk-1"), [1.0, 0.0, 0.0])]
        index.train(training_vectors)

        result = index.delete(ChunkId("non-existing"))

        assert result is False
        assert index.size() == 1

    def test_delete_and_search(self) -> None:
        """Test that deleted vectors don't appear in search results."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.0, 0.0]),
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        # Delete chunk-2
        index.delete(ChunkId("chunk-2"))

        # Search should not return chunk-2
        results = index.search(query=[1.0, 0.0, 0.0], k=3, nprobe=2)

        chunk_ids = [cid for cid, _ in results]
        assert ChunkId("chunk-2") not in chunk_ids
        assert len(results) == 2

    def test_delete_and_reinsert(self) -> None:
        """Test that we can reinsert after deletion."""
        index = IVFIndex(dimension=3, n_clusters=2)

        chunk_id = ChunkId("chunk-1")
        vector = [1.0, 0.0, 0.0]

        training_vectors = [(chunk_id, vector)]
        index.train(training_vectors)

        index.delete(chunk_id)
        index.insert(chunk_id, vector)  # Should not raise

        assert index.size() == 1


class TestIVFIndexSerialization:
    """Test IVF index serialization (get_state/from_state)."""

    def test_serialize_untrained_index(self) -> None:
        """Test serializing an untrained index."""
        index = IVFIndex(dimension=128, n_clusters=10)

        state = index.get_state()

        assert state["dimension"] == 128
        assert state["n_clusters"] == 10
        assert state["is_trained"] is False
        assert state["centroids"] is None

    def test_serialize_trained_index(self) -> None:
        """Test serializing a trained index."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        state = index.get_state()

        assert state["is_trained"] is True
        assert state["centroids"] is not None
        assert len(state["centroids"]) == 2  # 2 clusters

    def test_serialize_and_deserialize(self) -> None:
        """Test round-trip serialization."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.9, 0.1, 0.0]),
            (ChunkId("chunk-3"), [0.0, 1.0, 0.0]),
            (ChunkId("chunk-4"), [0.1, 0.9, 0.0]),
        ]
        index.train(training_vectors)

        # Serialize
        state = index.get_state()

        # Deserialize
        restored_index = IVFIndex.from_state(state)

        # Check properties match
        assert restored_index.dimension() == index.dimension()
        assert restored_index.size() == index.size()
        assert restored_index.is_trained() == index.is_trained()

        # Check search results match
        query = [1.0, 0.0, 0.0]
        original_results = index.search(query, k=4, nprobe=2)
        restored_results = restored_index.search(query, k=4, nprobe=2)

        assert len(original_results) == len(restored_results)
        for (cid1, sim1), (cid2, sim2) in zip(original_results, restored_results):
            assert cid1 == cid2
            assert abs(sim1 - sim2) < 1e-6

    def test_deserialize_invalid_state_missing_key(self) -> None:
        """Test that deserializing with missing key raises ValueError."""
        invalid_state = {
            "dimension": 3,
            # Missing required keys
        }

        with pytest.raises(ValueError, match="Missing required state key"):
            IVFIndex.from_state(invalid_state)

    def test_deserialize_invalid_state_wrong_type(self) -> None:
        """Test that deserializing with wrong type raises ValueError."""
        invalid_state = {
            "dimension": "not-a-number",  # Should be int
            "n_clusters": 2,
            "max_iterations": 20,
            "tolerance": 1e-4,
            "is_trained": False,
            "centroids": None,
            "inverted_lists": {},
        }

        with pytest.raises(ValueError, match="Invalid state format"):
            IVFIndex.from_state(invalid_state)


class TestIVFIndexMetadata:
    """Test IVF index metadata methods."""

    def test_size_empty(self) -> None:
        """Test size of untrained index."""
        index = IVFIndex(dimension=3, n_clusters=2)
        assert index.size() == 0

    def test_size_after_training(self) -> None:
        """Test size after training."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(5)]
        index.train(training_vectors)

        assert index.size() == 5

    def test_size_after_inserts(self) -> None:
        """Test size after inserting additional vectors."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(3)]
        index.train(training_vectors)

        # Insert 2 more
        index.insert(ChunkId("chunk-3"), [3.0, 0.0, 0.0])
        index.insert(ChunkId("chunk-4"), [4.0, 0.0, 0.0])

        assert index.size() == 5

    def test_size_after_deletes(self) -> None:
        """Test size after deletions."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [(ChunkId(f"chunk-{i}"), [float(i), 0.0, 0.0]) for i in range(5)]
        index.train(training_vectors)

        # Delete 2 vectors
        index.delete(ChunkId("chunk-0"))
        index.delete(ChunkId("chunk-2"))

        assert index.size() == 3

    def test_dimension(self) -> None:
        """Test dimension method."""
        index = IVFIndex(dimension=512, n_clusters=10)
        assert index.dimension() == 512

    def test_is_trained(self) -> None:
        """Test is_trained method."""
        index = IVFIndex(dimension=3, n_clusters=2)

        assert index.is_trained() is False

        training_vectors = [(ChunkId("chunk-1"), [1.0, 0.0, 0.0])]
        index.train(training_vectors)

        assert index.is_trained() is True


class TestIVFIndexEdgeCases:
    """Test edge cases and corner scenarios."""

    def test_search_with_zero_query_vector(self) -> None:
        """Test searching with a zero vector query."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        # Zero vector query
        results = index.search(query=[0.0, 0.0, 0.0], k=2, nprobe=2)

        # Should still return results
        assert len(results) == 2

    def test_train_with_single_vector(self) -> None:
        """Test training with only one vector."""
        index = IVFIndex(dimension=3, n_clusters=5)

        # Only 1 training vector
        training_vectors = [(ChunkId("chunk-1"), [1.0, 0.0, 0.0])]

        index.train(training_vectors)

        # Should work (will create 1 cluster instead of 5)
        assert index.is_trained() is True
        assert index.size() == 1

    def test_large_nprobe(self) -> None:
        """Test with nprobe larger than number of clusters."""
        index = IVFIndex(dimension=3, n_clusters=2)

        training_vectors = [
            (ChunkId("chunk-1"), [1.0, 0.0, 0.0]),
            (ChunkId("chunk-2"), [0.0, 1.0, 0.0]),
        ]
        index.train(training_vectors)

        # nprobe=100 but only 2 clusters
        results = index.search(query=[1.0, 0.0, 0.0], k=2, nprobe=100)

        # Should work (will search all 2 clusters)
        assert len(results) == 2

    def test_high_dimensional_vectors(self) -> None:
        """Test with high-dimensional vectors (e.g., 1536 for OpenAI)."""
        dimension = 1536
        index = IVFIndex(dimension=dimension, n_clusters=5)

        # Create a few high-dimensional vectors
        training_vectors = [
            (ChunkId(f"chunk-{i}"), [float((i * j) % 10) for j in range(dimension)])
            for i in range(10)
        ]
        index.train(training_vectors)

        # Search should work
        query = [1.0] * dimension
        results = index.search(query, k=5, nprobe=3)

        assert len(results) == 5
