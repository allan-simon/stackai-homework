"""Test to verify IVFIndex insert performance is O(1) amortized, not O(n²).

This test validates the fix for the vstack bug where every insert was doing
O(n) work, resulting in O(n²) total cost for n sequential inserts.

After the fix, inserts should be O(1) amortized since we just append to a list.
"""

import time

import numpy as np

from vectordb.domain.types import ChunkId
from vectordb.indexing import IVFIndex


def test_ivf_insert_is_o1_amortized():
    """Verify that sequential inserts are O(1) amortized, not O(n²).

    The bug was that every insert did vstack([existing_array, new_vector]),
    which copies all existing vectors. This results in:
    - Insert 1: copy 0 vectors
    - Insert 2: copy 1 vector
    - Insert 3: copy 2 vectors
    - Total: 0 + 1 + 2 + ... + (n-1) = O(n²)

    After the fix, inserts just append to a list, which is O(1) per insert.
    We verify this by timing inserts and checking that time grows linearly,
    not quadratically.
    """
    dimension = 128
    n_clusters = 10

    # Create and train index
    index = IVFIndex(dimension=dimension, n_clusters=n_clusters)

    # Train with initial vectors
    training_size = 100
    training_vectors = [
        (ChunkId(f"train-{i}"), np.random.randn(dimension).tolist()) for i in range(training_size)
    ]
    index.train(training_vectors)

    # Test insert performance at different scales
    # If O(1): time should grow linearly with n
    # If O(n²): time should grow quadratically with n
    test_sizes = [100, 200, 400]
    insert_times = []

    for test_size in test_sizes:
        # Create fresh index for each test
        test_index = IVFIndex(dimension=dimension, n_clusters=n_clusters)
        test_index.train(training_vectors)

        # Time sequential inserts
        start = time.time()
        for i in range(test_size):
            vec = np.random.randn(dimension)
            test_index.insert(ChunkId(f"test-{i}"), vec.tolist())
        elapsed = time.time() - start
        insert_times.append(elapsed)

        print(
            f"Inserted {test_size} vectors in {elapsed:.4f}s ({elapsed/test_size*1000:.2f}ms per insert)"
        )

    # Check that time grows linearly (or sub-linearly), not quadratically
    # For O(1) amortized: time_400 / time_100 ≈ 4 (linear growth)
    # For O(n²): time_400 / time_100 ≈ 16 (quadratic growth)

    time_100, time_200, time_400 = insert_times

    # Ratio of time_400 to time_100
    ratio = time_400 / time_100

    print(f"\nTime ratio (400 inserts / 100 inserts): {ratio:.2f}")
    print("Expected for O(1): ~4x (linear)")
    print("Expected for O(n²): ~16x (quadratic)")

    # Allow some slack for noise, but should be much closer to 4 than 16
    # If ratio > 10, it's likely O(n²) behavior
    assert ratio < 10, (
        f"Insert performance appears to be O(n²)! "
        f"Time ratio {ratio:.2f}x is too high (expected ~4x for O(1))"
    )

    # Also check 200 vs 100
    ratio_200 = time_200 / time_100
    print(f"Time ratio (200 inserts / 100 inserts): {ratio_200:.2f}")
    assert ratio_200 < 5, (
        f"Insert performance appears to be O(n²)! "
        f"Time ratio {ratio_200:.2f}x is too high (expected ~2x for O(1))"
    )


def test_ivf_search_works_after_inserts():
    """Verify that search still works correctly after the fix.

    The fix changes how vectors are stored (as lists instead of numpy arrays),
    so we need to verify that search still produces correct results.
    """
    dimension = 128
    n_clusters = 10

    # Create and train index
    index = IVFIndex(dimension=dimension, n_clusters=n_clusters)

    # Train with initial vectors
    training_vectors = [
        (ChunkId(f"train-{i}"), np.random.randn(dimension).tolist()) for i in range(100)
    ]
    index.train(training_vectors)

    # Insert some test vectors after training
    test_vectors = []
    for i in range(50):
        vec = np.random.randn(dimension)
        vec = vec / np.linalg.norm(vec)  # Normalize
        test_vectors.append(vec)
        index.insert(ChunkId(f"test-{i}"), vec.tolist())

    # Search for each test vector - should find itself
    for i, query_vec in enumerate(test_vectors[:10]):  # Test first 10
        results = index.search(query_vec.tolist(), k=5, nprobe=n_clusters)

        # Should find at least the query vector itself
        assert len(results) > 0, f"Search returned no results for vector {i}"

        # The top result should be the query vector itself (or very close)
        top_chunk_id, top_score = results[0]
        assert top_score > 0.99, (
            f"Top result for query {i} has low similarity {top_score:.4f}, "
            f"expected ~1.0 (should find itself)"
        )


def test_ivf_serialization_works_with_lists():
    """Verify that serialization/deserialization works with the new list format."""
    dimension = 64
    n_clusters = 5

    # Create and train index
    index = IVFIndex(dimension=dimension, n_clusters=n_clusters)

    training_vectors = [
        (ChunkId(f"train-{i}"), np.random.randn(dimension).tolist()) for i in range(50)
    ]
    index.train(training_vectors)

    # Insert additional vectors
    for i in range(20):
        vec = np.random.randn(dimension)
        index.insert(ChunkId(f"test-{i}"), vec.tolist())

    # Serialize
    state = index.get_state()

    # Verify serialized state has the expected structure
    assert "inverted_lists" in state
    assert len(state["inverted_lists"]) == n_clusters

    # Deserialize
    restored_index = IVFIndex.from_state(state)

    # Verify restored index has same size
    assert restored_index.size() == index.size()

    # Verify search works on restored index
    query = np.random.randn(dimension)
    results = restored_index.search(query.tolist(), k=5, nprobe=n_clusters)
    assert len(results) > 0, "Search on restored index returned no results"

    # Verify we can still insert into restored index
    new_vec = np.random.randn(dimension)
    restored_index.insert(ChunkId("new-after-restore"), new_vec.tolist())
    assert restored_index.size() == index.size() + 1


def test_ivf_delete_works_with_lists():
    """Verify that delete works correctly with the new list format."""
    dimension = 64
    n_clusters = 5

    # Create and train index
    index = IVFIndex(dimension=dimension, n_clusters=n_clusters)

    training_vectors = [
        (ChunkId(f"train-{i}"), np.random.randn(dimension).tolist()) for i in range(50)
    ]
    index.train(training_vectors)

    # Insert test vectors
    for i in range(20):
        vec = np.random.randn(dimension)
        index.insert(ChunkId(f"test-{i}"), vec.tolist())

    initial_size = index.size()

    # Delete some vectors
    assert index.delete(ChunkId("test-5")), "Failed to delete test-5"
    assert index.delete(ChunkId("test-10")), "Failed to delete test-10"

    # Verify size decreased
    assert index.size() == initial_size - 2

    # Verify deleted vectors are gone
    assert not index.delete(ChunkId("test-5")), "Should not be able to delete test-5 again"

    # Verify search still works after deletions
    query = np.random.randn(dimension)
    results = index.search(query.tolist(), k=5, nprobe=n_clusters)
    assert len(results) > 0, "Search returned no results after deletions"

    # Verify deleted chunks are not in results
    result_ids = {chunk_id for chunk_id, _ in results}
    assert ChunkId("test-5") not in result_ids
    assert ChunkId("test-10") not in result_ids


if __name__ == "__main__":
    # Run tests manually for quick verification
    print("Testing IVF insert performance (O(1) amortized)...")
    test_ivf_insert_is_o1_amortized()
    print("\n✓ Insert performance test passed!\n")

    print("Testing IVF search after inserts...")
    test_ivf_search_works_after_inserts()
    print("✓ Search test passed!\n")

    print("Testing IVF serialization with lists...")
    test_ivf_serialization_works_with_lists()
    print("✓ Serialization test passed!\n")

    print("Testing IVF delete with lists...")
    test_ivf_delete_works_with_lists()
    print("✓ Delete test passed!\n")

    print("All tests passed! ✓")
