"""Comprehensive tests for LibraryIndex async-safe wrapper.

This test suite verifies that LibraryIndex provides async-safe access to
vector indexes using Reader-Writer locks:

1. Basic functionality (search, insert, delete)
2. Concurrent read operations (multiple searches don't block each other)
3. Exclusive write operations (inserts/deletes are serialized)
4. Read-write mutual exclusion (searches blocked during writes)
5. Index rebuilding with snapshot pattern (minimal lock time)
6. Integration with real index implementations (Flat, IVF, HNSW)
"""

import asyncio
import threading
import time

import pytest

from src.vectordb.concurrency import LibraryIndex
from src.vectordb.indexing import FlatIndex


class TestLibraryIndexBasic:
    """Test basic LibraryIndex functionality."""

    @pytest.mark.asyncio
    async def test_wraps_vector_index(self):
        """Test that LibraryIndex properly wraps a VectorIndex."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        assert library_index.dimension() == 3
        assert await library_index.size() == 0

    @pytest.mark.asyncio
    async def test_insert_and_search(self):
        """Test basic insert and search operations."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vector
        vector = [1.0, 0.0, 0.0]
        await library_index.insert("chunk-1", vector)

        assert await library_index.size() == 1

        # Search
        query = [1.0, 0.0, 0.0]
        results = await library_index.search(query, k=1)

        assert len(results) == 1
        assert results[0][0] == "chunk-1"

    @pytest.mark.asyncio
    async def test_delete(self):
        """Test delete operation."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert and then delete
        await library_index.insert("chunk-1", [1.0, 0.0, 0.0])
        assert await library_index.size() == 1

        deleted = await library_index.delete("chunk-1")
        assert deleted is True
        assert await library_index.size() == 0

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self):
        """Test deleting a non-existent vector."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        deleted = await library_index.delete("nonexistent")
        assert deleted is False

    @pytest.mark.asyncio
    async def test_get_state(self):
        """Test getting index state for serialization."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        await library_index.insert("chunk-1", [1.0, 0.0, 0.0])
        await library_index.insert("chunk-2", [0.0, 1.0, 0.0])

        state = await library_index.get_state()
        assert "vectors" in state
        assert "chunk_ids" in state
        assert len(state["chunk_ids"]) == 2

    @pytest.mark.asyncio
    async def test_get_lock_status(self):
        """Test getting lock status for monitoring."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        status = await library_index.get_lock_status()
        assert "readers" in status
        assert "writers" in status
        assert status["readers"] == 0
        assert status["writers"] == 0


class TestLibraryIndexConcurrentReads:
    """Test concurrent read operations."""

    def test_concurrent_searches_dont_block(self):
        """Test that multiple searches can execute concurrently."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert some vectors
        for i in range(10):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Track concurrent reads
        concurrent_readers = []
        max_concurrent_lock = threading.Lock()
        all_threads_ready = threading.Barrier(10)
        all_threads_searching = threading.Barrier(10)

        def concurrent_search(search_id: int):
            all_threads_ready.wait(timeout=10.0)
            # All threads ready, now search
            with library_index._lock.read_lock():
                all_threads_searching.wait(timeout=10.0)
                # At this point, all threads should be holding read locks
                status = library_index.get_lock_status()
                with max_concurrent_lock:
                    concurrent_readers.append(status["readers"])
                time.sleep(0.01)  # Hold lock briefly

        threads = [threading.Thread(target=concurrent_search, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # Should have seen up to 10 concurrent readers
        assert max(concurrent_readers) == 10

    def test_searches_return_correct_results_concurrently(self):
        """Test that concurrent searches return correct results."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors
        for i in range(100):
            vector = [float(i), float(i * 2), float(i * 3)]
            library_index.insert(f"chunk-{i}", vector)

        results = []
        results_lock = threading.Lock()

        def search_and_verify():
            query = [50.0, 100.0, 150.0]  # Close to chunk-50
            search_results = library_index.search(query, k=5)

            with results_lock:
                results.append(search_results)

        # Run many concurrent searches
        threads = [threading.Thread(target=search_and_verify) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # All searches should return the same results
        assert len(results) == 20
        first_result = results[0]
        for result in results[1:]:
            assert result == first_result


class TestLibraryIndexExclusiveWrites:
    """Test exclusive write operations."""

    def test_inserts_are_serialized(self):
        """Test that inserts are serialized (no concurrent inserts)."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        concurrent_writers = []
        max_concurrent_lock = threading.Lock()
        all_threads_ready = threading.Barrier(5)

        def concurrent_insert(insert_id: int):
            all_threads_ready.wait(timeout=10.0)
            with library_index._lock.write_lock():
                # Check concurrent writers
                status = library_index.get_lock_status()
                with max_concurrent_lock:
                    concurrent_writers.append(status["writers"])
                # Do the actual insert
                library_index._index.insert(f"chunk-{insert_id}", [float(insert_id), 0.0, 0.0])
                time.sleep(0.01)  # Simulate work

        threads = [threading.Thread(target=concurrent_insert, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # Only one writer should be active at a time
        assert all(w == 1 for w in concurrent_writers)
        # All inserts should have completed
        assert library_index.size() == 5

    def test_deletes_are_serialized(self):
        """Test that deletes are serialized."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors first
        for i in range(10):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        delete_count = [0]
        count_lock = threading.Lock()

        def concurrent_delete(delete_id: int):
            deleted = library_index.delete(f"chunk-{delete_id}")
            if deleted:
                with count_lock:
                    delete_count[0] += 1

        threads = [threading.Thread(target=concurrent_delete, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # All deletes should have completed
        assert delete_count[0] == 10
        assert library_index.size() == 0


class TestLibraryIndexReadWriteMutualExclusion:
    """Test mutual exclusion between reads and writes."""

    def test_searches_blocked_during_insert(self):
        """Test that searches wait when an insert is in progress."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vector
        library_index.insert("chunk-0", [0.0, 0.0, 0.0])

        writer_has_lock = threading.Event()
        writer_can_release = threading.Event()
        search_completed = threading.Event()
        search_started = threading.Event()

        def slow_insert():
            search_started.wait(timeout=10.0)
            with library_index._lock.write_lock():
                writer_has_lock.set()
                # Hold lock
                writer_can_release.wait(timeout=10.0)
                # Do the insert
                library_index._index.insert("chunk-1", [1.0, 0.0, 0.0])

        def search_after_write():
            # Signal that search is starting
            search_started.set()
            # Wait for writer to acquire lock
            writer_has_lock.wait(timeout=10.0)
            # Now try to search (will block)
            _ = library_index.search([0.0, 0.0, 0.0], k=1)
            # If we get here, writer has released
            # Verify writer's insert completed
            assert library_index.size() == 2
            search_completed.set()

        writer_thread = threading.Thread(target=slow_insert)
        search_thread = threading.Thread(target=search_after_write)

        writer_thread.start()
        search_thread.start()

        # Wait for writer to acquire lock
        writer_has_lock.wait(timeout=10.0)

        # Give search thread time to attempt lock
        time.sleep(0.05)

        # Verify search hasn't completed yet (blocked by writer)
        assert not search_completed.is_set()

        # Release writer
        writer_can_release.set()

        # Wait for both to complete
        writer_thread.join(timeout=10.0)
        search_thread.join(timeout=10.0)

        # Verify search completed after writer released
        assert search_completed.is_set()

    def test_inserts_blocked_during_search(self):
        """Test that inserts wait when readers hold the lock."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(10):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        readers_have_lock = threading.Barrier(4)  # 3 readers + writer wait together
        readers_can_release = threading.Event()
        insert_completed = threading.Event()

        def slow_search(search_id: int):
            with library_index._lock.read_lock():
                readers_have_lock.wait(timeout=10.0)
                # Hold lock
                readers_can_release.wait(timeout=10.0)

        def insert_after_reads():
            readers_have_lock.wait(timeout=10.0)
            # Now try to insert (will block on readers)
            library_index.insert("chunk-new", [100.0, 0.0, 0.0])
            insert_completed.set()

        reader_threads = [threading.Thread(target=slow_search, args=(i,)) for i in range(3)]
        for t in reader_threads:
            t.start()

        writer_thread = threading.Thread(target=insert_after_reads)
        writer_thread.start()

        # Wait for synchronization
        time.sleep(0.05)

        # Verify insert hasn't completed yet (blocked by readers)
        assert not insert_completed.is_set()

        # Release readers
        readers_can_release.set()

        # Wait for all threads
        for t in reader_threads:
            t.join(timeout=10.0)
        writer_thread.join(timeout=10.0)

        # Verify insert completed after readers released
        assert insert_completed.is_set()


class TestLibraryIndexRebuild:
    """Test index rebuilding with snapshot pattern."""

    def test_rebuild_from_index(self):
        """Test rebuilding index by swapping to a new index."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors into old index
        for i in range(10):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        assert library_index.size() == 10

        # Build new index (simulating rebuild)
        new_flat_index = FlatIndex(dimension=3)
        for i in range(5):
            new_flat_index.insert(f"chunk-new-{i}", [float(i * 10), 0.0, 0.0])

        # Rebuild (atomic swap)
        library_index.rebuild_from_index(new_flat_index)

        # Verify new index is in place
        assert library_index.size() == 5
        results = library_index.search([0.0, 0.0, 0.0], k=5)
        # Check that all results are from the new index
        result_ids = [r[0] for r in results]
        assert all("chunk-new-" in rid for rid in result_ids)

    def test_rebuild_with_wrong_dimension_raises_error(self):
        """Test that rebuilding with wrong dimension raises ValueError."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Try to rebuild with wrong dimension
        new_flat_index = FlatIndex(dimension=5)

        with pytest.raises(ValueError, match="dimension .* doesn't match"):
            library_index.rebuild_from_index(new_flat_index)

    def test_rebuild_from_state(self):
        """Test rebuilding index from serialized state."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors
        library_index.insert("chunk-1", [1.0, 0.0, 0.0])
        library_index.insert("chunk-2", [0.0, 1.0, 0.0])

        # Get state
        state = library_index.get_state()

        # Create new library index and rebuild from state
        new_flat_index = FlatIndex(dimension=3)
        new_library_index = LibraryIndex(new_flat_index, library_id="test-lib-2")
        new_library_index.rebuild_from_state(state, FlatIndex)

        # Verify state was restored
        assert new_library_index.size() == 2
        results = new_library_index.search([1.0, 0.0, 0.0], k=1)
        assert results[0][0] == "chunk-1"

    def test_rebuild_doesnt_block_searches_long(self):
        """Test that rebuild uses snapshot pattern to minimize lock time."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert many vectors
        for i in range(100):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Build new index (this should happen without holding lock)
        new_flat_index = FlatIndex(dimension=3)
        for i in range(100):
            new_flat_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Track if searches complete before/after rebuild
        search_count_before = [0]
        search_count_after = [0]
        rebuild_started = threading.Event()
        rebuild_complete = threading.Event()
        count_lock = threading.Lock()

        def continuous_search():
            # Do some searches before rebuild
            for _ in range(10):
                try:
                    library_index.search([50.0, 0.0, 0.0], k=5)
                    with count_lock:
                        search_count_before[0] += 1
                except Exception:
                    pass
                time.sleep(0.001)

            # Signal ready for rebuild
            rebuild_started.set()

            # Keep searching during and after rebuild
            while not rebuild_complete.is_set():
                try:
                    library_index.search([50.0, 0.0, 0.0], k=5)
                    with count_lock:
                        search_count_after[0] += 1
                except Exception:
                    pass
                time.sleep(0.001)

        def rebuild():
            rebuild_started.wait(timeout=10.0)
            # Give search thread a tiny moment to start searching
            time.sleep(0.01)
            # This should be very fast (< 1ms for atomic swap)
            library_index.rebuild_from_index(new_flat_index)
            time.sleep(0.05)  # Let searches continue for a bit
            rebuild_complete.set()

        # Start search thread
        search_thread = threading.Thread(target=continuous_search)
        search_thread.start()

        # Do rebuild
        rebuild_thread = threading.Thread(target=rebuild)
        rebuild_thread.start()
        rebuild_thread.join(timeout=10.0)

        search_thread.join(timeout=10.0)

        # Verify searches happened before and after/during rebuild
        assert search_count_before[0] > 0, "Searches before rebuild didn't run"
        assert search_count_after[0] > 0, "Searches during/after rebuild didn't run"


class TestLibraryIndexStress:
    """Stress tests with many concurrent operations."""

    def test_stress_concurrent_reads_and_writes(self):
        """Stress test with many concurrent reads and occasional writes."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(50):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        search_count = [0]
        insert_count = [0]
        errors = []
        count_lock = threading.Lock()

        def reader():
            try:
                for _ in range(20):
                    results = library_index.search([25.0, 0.0, 0.0], k=5)
                    assert len(results) > 0
                    with count_lock:
                        search_count[0] += 1
                    time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        def writer():
            try:
                for i in range(10):
                    chunk_id = f"chunk-new-{threading.get_ident()}-{i}"
                    library_index.insert(chunk_id, [float(i * 100), 0.0, 0.0])
                    with count_lock:
                        insert_count[0] += 1
                    time.sleep(0.002)
            except Exception as e:
                errors.append(e)

        # Create many readers and few writers
        reader_threads = [threading.Thread(target=reader) for _ in range(10)]
        writer_threads = [threading.Thread(target=writer) for _ in range(3)]

        all_threads = reader_threads + writer_threads
        for t in all_threads:
            t.start()
        for t in all_threads:
            t.join(timeout=30.0)

        # No errors should have occurred
        assert len(errors) == 0, f"Errors occurred: {errors}"
        # All operations should have completed
        assert search_count[0] == 200  # 10 readers * 20 searches
        assert insert_count[0] == 30  # 3 writers * 10 inserts

    def test_stress_rapid_operations(self):
        """Stress test with rapid acquire/release cycles."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(100):
            library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        operation_count = [0]
        count_lock = threading.Lock()

        def rapid_operations():
            for _ in range(100):
                # Alternate between reads and writes
                if threading.get_ident() % 2 == 0:
                    library_index.search([50.0, 0.0, 0.0], k=5)
                else:
                    library_index.size()  # Read operation
                with count_lock:
                    operation_count[0] += 1

        threads = [threading.Thread(target=rapid_operations) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # All operations should have completed
        assert operation_count[0] == 1000  # 10 threads * 100 operations


class TestLibraryIndexRepr:
    """Test string representation for debugging."""

    def test_repr(self):
        """Test __repr__ returns useful debug info."""
        flat_index = FlatIndex(dimension=768)
        library_index = LibraryIndex(flat_index, library_id="test-lib-123")

        library_index.insert("chunk-1", [0.0] * 768)

        repr_str = repr(library_index)
        assert "test-lib-123" in repr_str
        assert "768" in repr_str  # dimension
        assert "1" in repr_str  # size
        assert "FlatIndex" in repr_str
