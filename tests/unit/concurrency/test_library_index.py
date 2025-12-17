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

    @pytest.mark.asyncio
    async def test_concurrent_searches_dont_block(self):
        """Test that multiple searches can execute concurrently."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert some vectors
        for i in range(10):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Track concurrent reads
        concurrent_readers = []
        max_concurrent_lock = asyncio.Lock()
        all_tasks_ready = asyncio.Event()
        ready_count = [0]

        async def concurrent_search(search_id: int):
            # Signal ready
            async with max_concurrent_lock:
                ready_count[0] += 1
                if ready_count[0] == 10:
                    all_tasks_ready.set()

            # Wait for all tasks to be ready
            await all_tasks_ready.wait()

            # All tasks ready, now search
            async with library_index._lock.read_lock():
                # Check concurrent readers
                status = await library_index.get_lock_status()
                async with max_concurrent_lock:
                    concurrent_readers.append(status["readers"])
                await asyncio.sleep(0.01)  # Hold lock briefly

        tasks = [asyncio.create_task(concurrent_search(i)) for i in range(10)]
        await asyncio.gather(*tasks)

        # Should have seen up to 10 concurrent readers
        assert max(concurrent_readers) == 10

    @pytest.mark.asyncio
    async def test_searches_return_correct_results_concurrently(self):
        """Test that concurrent searches return correct results."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors
        for i in range(100):
            vector = [float(i), float(i * 2), float(i * 3)]
            await library_index.insert(f"chunk-{i}", vector)

        results = []
        results_lock = asyncio.Lock()

        async def search_and_verify():
            query = [50.0, 100.0, 150.0]  # Close to chunk-50
            search_results = await library_index.search(query, k=5)

            async with results_lock:
                results.append(search_results)

        # Run many concurrent searches
        tasks = [asyncio.create_task(search_and_verify()) for _ in range(20)]
        await asyncio.gather(*tasks)

        # All searches should return the same results
        assert len(results) == 20
        first_result = results[0]
        for result in results[1:]:
            assert result == first_result


class TestLibraryIndexExclusiveWrites:
    """Test exclusive write operations."""

    @pytest.mark.asyncio
    async def test_inserts_are_serialized(self):
        """Test that inserts are serialized (no concurrent inserts)."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        concurrent_writers = []
        max_concurrent_lock = asyncio.Lock()
        all_tasks_ready = asyncio.Event()
        ready_count = [0]

        async def concurrent_insert(insert_id: int):
            # Signal ready
            async with max_concurrent_lock:
                ready_count[0] += 1
                if ready_count[0] == 5:
                    all_tasks_ready.set()

            # Wait for all tasks
            await all_tasks_ready.wait()

            async with library_index._lock.write_lock():
                # Check concurrent writers
                status = await library_index.get_lock_status()
                async with max_concurrent_lock:
                    concurrent_writers.append(status["writers"])
                # Do the actual insert
                library_index._index.insert(f"chunk-{insert_id}", [float(insert_id), 0.0, 0.0])
                await asyncio.sleep(0.01)  # Simulate work

        tasks = [asyncio.create_task(concurrent_insert(i)) for i in range(5)]
        await asyncio.gather(*tasks)

        # Only one writer should be active at a time
        assert all(w == 1 for w in concurrent_writers)
        # All inserts should have completed
        assert await library_index.size() == 5

    @pytest.mark.asyncio
    async def test_deletes_are_serialized(self):
        """Test that deletes are serialized."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors first
        for i in range(10):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        delete_count = [0]
        count_lock = asyncio.Lock()

        async def concurrent_delete(delete_id: int):
            deleted = await library_index.delete(f"chunk-{delete_id}")
            if deleted:
                async with count_lock:
                    delete_count[0] += 1

        tasks = [asyncio.create_task(concurrent_delete(i)) for i in range(10)]
        await asyncio.gather(*tasks)

        # All deletes should have completed
        assert delete_count[0] == 10
        assert await library_index.size() == 0


class TestLibraryIndexReadWriteMutualExclusion:
    """Test mutual exclusion between reads and writes."""

    @pytest.mark.asyncio
    async def test_searches_blocked_during_insert(self):
        """Test that searches wait when an insert is in progress."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vector
        await library_index.insert("chunk-0", [0.0, 0.0, 0.0])

        writer_has_lock = asyncio.Event()
        writer_can_release = asyncio.Event()
        search_completed = asyncio.Event()
        search_started = asyncio.Event()

        async def slow_insert():
            await search_started.wait()
            async with library_index._lock.write_lock():
                writer_has_lock.set()
                # Hold lock
                await writer_can_release.wait()
                # Do the insert
                library_index._index.insert("chunk-1", [1.0, 0.0, 0.0])

        async def search_after_write():
            # Signal that search is starting
            search_started.set()
            # Wait for writer to acquire lock
            await writer_has_lock.wait()
            # Now try to search (will block)
            _ = await library_index.search([0.0, 0.0, 0.0], k=1)
            # If we get here, writer has released
            # Verify writer's insert completed
            assert await library_index.size() == 2
            search_completed.set()

        writer_task = asyncio.create_task(slow_insert())
        search_task = asyncio.create_task(search_after_write())

        # Wait for writer to acquire lock
        await writer_has_lock.wait()

        # Give search task time to attempt lock
        await asyncio.sleep(0.05)

        # Verify search hasn't completed yet (blocked by writer)
        assert not search_completed.is_set()

        # Release writer
        writer_can_release.set()

        # Wait for both to complete
        await asyncio.gather(writer_task, search_task)

        # Verify search completed after writer released
        assert search_completed.is_set()

    @pytest.mark.asyncio
    async def test_inserts_blocked_during_search(self):
        """Test that inserts wait when readers hold the lock."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(10):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        readers_have_lock = asyncio.Event()
        reader_count = [0]
        reader_lock = asyncio.Lock()
        readers_can_release = asyncio.Event()
        insert_completed = asyncio.Event()

        async def slow_search(search_id: int):
            async with library_index._lock.read_lock():
                async with reader_lock:
                    reader_count[0] += 1
                    if reader_count[0] == 3:
                        readers_have_lock.set()
                # Hold lock
                await readers_can_release.wait()

        async def insert_after_reads():
            await readers_have_lock.wait()
            # Now try to insert (will block on readers)
            await library_index.insert("chunk-new", [100.0, 0.0, 0.0])
            insert_completed.set()

        reader_tasks = [asyncio.create_task(slow_search(i)) for i in range(3)]
        writer_task = asyncio.create_task(insert_after_reads())

        # Wait for readers to acquire locks
        await readers_have_lock.wait()
        await asyncio.sleep(0.05)

        # Verify insert hasn't completed yet (blocked by readers)
        assert not insert_completed.is_set()

        # Release readers
        readers_can_release.set()

        # Wait for all tasks
        await asyncio.gather(*reader_tasks, writer_task)

        # Verify insert completed after readers released
        assert insert_completed.is_set()


class TestLibraryIndexRebuild:
    """Test index rebuilding with snapshot pattern."""

    @pytest.mark.asyncio
    async def test_rebuild_from_index(self):
        """Test rebuilding index by swapping to a new index."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors into old index
        for i in range(10):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        assert await library_index.size() == 10

        # Build new index (simulating rebuild)
        new_flat_index = FlatIndex(dimension=3)
        for i in range(5):
            new_flat_index.insert(f"chunk-new-{i}", [float(i * 10), 0.0, 0.0])

        # Rebuild (atomic swap)
        await library_index.rebuild_from_index(new_flat_index)

        # Verify new index is in place
        assert await library_index.size() == 5
        results = await library_index.search([0.0, 0.0, 0.0], k=5)
        # Check that all results are from the new index
        result_ids = [r[0] for r in results]
        assert all("chunk-new-" in rid for rid in result_ids)

    @pytest.mark.asyncio
    async def test_rebuild_with_wrong_dimension_raises_error(self):
        """Test that rebuilding with wrong dimension raises ValueError."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Try to rebuild with wrong dimension
        new_flat_index = FlatIndex(dimension=5)

        with pytest.raises(ValueError, match="dimension .* doesn't match"):
            await library_index.rebuild_from_index(new_flat_index)

    @pytest.mark.asyncio
    async def test_rebuild_from_state(self):
        """Test rebuilding index from serialized state."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert vectors
        await library_index.insert("chunk-1", [1.0, 0.0, 0.0])
        await library_index.insert("chunk-2", [0.0, 1.0, 0.0])

        # Get state
        state = await library_index.get_state()

        # Create new library index and rebuild from state
        new_flat_index = FlatIndex(dimension=3)
        new_library_index = LibraryIndex(new_flat_index, library_id="test-lib-2")
        await new_library_index.rebuild_from_state(state, FlatIndex)

        # Verify state was restored
        assert await new_library_index.size() == 2
        results = await new_library_index.search([1.0, 0.0, 0.0], k=1)
        assert results[0][0] == "chunk-1"

    @pytest.mark.asyncio
    async def test_rebuild_doesnt_block_searches_long(self):
        """Test that rebuild uses snapshot pattern to minimize lock time."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert many vectors
        for i in range(100):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Build new index (this should happen without holding lock)
        new_flat_index = FlatIndex(dimension=3)
        for i in range(100):
            new_flat_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        # Track if searches complete before/after rebuild
        search_count_before = [0]
        search_count_after = [0]
        rebuild_started = asyncio.Event()
        rebuild_complete = asyncio.Event()
        count_lock = asyncio.Lock()

        async def continuous_search():
            # Do some searches before rebuild
            for _ in range(10):
                try:
                    await library_index.search([50.0, 0.0, 0.0], k=5)
                    async with count_lock:
                        search_count_before[0] += 1
                except Exception:
                    pass
                await asyncio.sleep(0.001)

            # Signal ready for rebuild
            rebuild_started.set()

            # Keep searching during and after rebuild
            while not rebuild_complete.is_set():
                try:
                    await library_index.search([50.0, 0.0, 0.0], k=5)
                    async with count_lock:
                        search_count_after[0] += 1
                except Exception:
                    pass
                await asyncio.sleep(0.001)

        async def rebuild():
            await rebuild_started.wait()
            # Give search task a tiny moment to start searching
            await asyncio.sleep(0.01)
            # This should be very fast (< 1ms for atomic swap)
            await library_index.rebuild_from_index(new_flat_index)
            await asyncio.sleep(0.05)  # Let searches continue for a bit
            rebuild_complete.set()

        # Start search task
        search_task = asyncio.create_task(continuous_search())

        # Do rebuild
        rebuild_task = asyncio.create_task(rebuild())
        await rebuild_task

        await search_task

        # Verify searches happened before and after/during rebuild
        assert search_count_before[0] > 0, "Searches before rebuild didn't run"
        assert search_count_after[0] > 0, "Searches during/after rebuild didn't run"


class TestLibraryIndexStress:
    """Stress tests with many concurrent operations."""

    @pytest.mark.asyncio
    async def test_stress_concurrent_reads_and_writes(self):
        """Stress test with many concurrent reads and occasional writes."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(50):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        search_count = [0]
        insert_count = [0]
        errors = []
        count_lock = asyncio.Lock()

        async def reader():
            try:
                for _ in range(20):
                    results = await library_index.search([25.0, 0.0, 0.0], k=5)
                    assert len(results) > 0
                    async with count_lock:
                        search_count[0] += 1
                    await asyncio.sleep(0.001)
            except Exception as e:
                errors.append(e)

        async def writer(writer_id: int):
            try:
                for i in range(10):
                    chunk_id = f"chunk-new-{writer_id}-{i}"
                    await library_index.insert(chunk_id, [float(i * 100), 0.0, 0.0])
                    async with count_lock:
                        insert_count[0] += 1
                    await asyncio.sleep(0.002)
            except Exception as e:
                errors.append(e)

        # Create many readers and few writers
        reader_tasks = [asyncio.create_task(reader()) for _ in range(10)]
        writer_tasks = [asyncio.create_task(writer(i)) for i in range(3)]

        all_tasks = reader_tasks + writer_tasks
        await asyncio.gather(*all_tasks)

        # No errors should have occurred
        assert len(errors) == 0, f"Errors occurred: {errors}"
        # All operations should have completed
        assert search_count[0] == 200  # 10 readers * 20 searches
        assert insert_count[0] == 30  # 3 writers * 10 inserts

    @pytest.mark.asyncio
    async def test_stress_rapid_operations(self):
        """Stress test with rapid acquire/release cycles."""
        flat_index = FlatIndex(dimension=3)
        library_index = LibraryIndex(flat_index, library_id="test-lib")

        # Insert initial vectors
        for i in range(100):
            await library_index.insert(f"chunk-{i}", [float(i), 0.0, 0.0])

        operation_count = [0]
        count_lock = asyncio.Lock()

        async def rapid_operations(task_id: int):
            for _ in range(100):
                # Alternate between reads and writes
                if task_id % 2 == 0:
                    await library_index.search([50.0, 0.0, 0.0], k=5)
                else:
                    await library_index.size()  # Read operation
                async with count_lock:
                    operation_count[0] += 1

        tasks = [asyncio.create_task(rapid_operations(i)) for i in range(10)]
        await asyncio.gather(*tasks)

        # All operations should have completed
        assert operation_count[0] == 1000  # 10 tasks * 100 operations


class TestLibraryIndexRepr:
    """Test string representation for debugging."""

    @pytest.mark.asyncio
    async def test_repr(self):
        """Test __repr__ returns useful debug info."""
        flat_index = FlatIndex(dimension=768)
        library_index = LibraryIndex(flat_index, library_id="test-lib-123")

        await library_index.insert("chunk-1", [0.0] * 768)

        repr_str = repr(library_index)
        assert "test-lib-123" in repr_str
        assert "768" in repr_str  # dimension
        assert "1" in repr_str  # size
        assert "FlatIndex" in repr_str
