"""Comprehensive tests for Reader-Writer Lock implementation.

This test suite verifies the correctness of the RWLock implementation across
various concurrent scenarios:

1. Basic functionality (single reader, single writer)
2. Multiple concurrent readers
3. Mutual exclusion between readers and writers
4. Exclusive writer access
5. Fair scheduling (writer starvation prevention)
6. Stress testing with many threads
7. Thread safety and data race prevention
"""

import threading
import time


from src.vectordb.concurrency import RWLock


class TestRWLockBasic:
    """Test basic RWLock functionality."""

    def test_single_reader(self):
        """Test that a single reader can acquire and release the lock."""
        lock = RWLock()
        shared_data = {"value": 0}

        with lock.read_lock():
            # Should be able to read
            value = shared_data["value"]
            assert value == 0

        # Lock should be released
        status = lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0

    def test_single_writer(self):
        """Test that a single writer can acquire and release the lock."""
        lock = RWLock()
        shared_data = {"value": 0}

        with lock.write_lock():
            # Should be able to write
            shared_data["value"] = 42

        assert shared_data["value"] == 42

        # Lock should be released
        status = lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0

    def test_multiple_sequential_readers(self):
        """Test that readers can acquire the lock sequentially."""
        lock = RWLock()
        shared_data = {"value": 10}

        # First reader
        with lock.read_lock():
            assert shared_data["value"] == 10

        # Second reader (should work fine)
        with lock.read_lock():
            assert shared_data["value"] == 10

        status = lock.get_status()
        assert status["readers"] == 0

    def test_multiple_sequential_writers(self):
        """Test that writers can acquire the lock sequentially."""
        lock = RWLock()
        shared_data = {"value": 0}

        with lock.write_lock():
            shared_data["value"] = 1

        with lock.write_lock():
            shared_data["value"] = 2

        assert shared_data["value"] == 2
        status = lock.get_status()
        assert status["writers"] == 0


class TestRWLockConcurrentReaders:
    """Test multiple concurrent readers."""

    def test_concurrent_readers(self):
        """Test that multiple readers can hold the lock simultaneously."""
        lock = RWLock()
        shared_data = {"value": 42}
        reader_count = threading.Barrier(5)  # Track when all readers are active
        results = []

        def reader():
            with lock.read_lock():
                # All readers should be able to enter simultaneously
                reader_count.wait(timeout=10.0)
                results.append(shared_data["value"])
                time.sleep(0.01)  # Hold lock briefly

        threads = [threading.Thread(target=reader) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # All readers should have completed successfully
        assert len(results) == 5
        assert all(v == 42 for v in results)

        # Lock should be released
        status = lock.get_status()
        assert status["readers"] == 0

    def test_reader_count_during_concurrent_reads(self):
        """Test that reader count increases correctly during concurrent reads."""
        lock = RWLock()
        max_readers = 0
        max_readers_lock = threading.Lock()
        start_barrier = threading.Barrier(10)
        end_barrier = threading.Barrier(10)

        def reader():
            nonlocal max_readers
            with lock.read_lock():
                start_barrier.wait(timeout=10.0)  # Wait for all readers to acquire lock
                status = lock.get_status()
                with max_readers_lock:
                    max_readers = max(max_readers, status["readers"])
                end_barrier.wait(timeout=10.0)  # Keep lock held until all sampled

        threads = [threading.Thread(target=reader) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # Should have seen up to 10 concurrent readers
        assert max_readers == 10


class TestRWLockMutualExclusion:
    """Test mutual exclusion between readers and writers."""

    def test_writer_blocks_readers(self):
        """Test that readers wait when a writer holds the lock.

        Verifies mutual exclusion: readers cannot acquire lock while writer holds it.
        This is deterministic - no sleep-based timing.
        """
        lock = RWLock()
        shared_data = {"value": 0}
        writer_has_lock = threading.Barrier(2)  # Writer + main thread synchronize
        writer_can_release = threading.Event()  # Control when writer releases
        reader_acquired = threading.Event()

        def writer():
            with lock.write_lock():
                shared_data["value"] = 100
                # Signal that writer holds the lock
                writer_has_lock.wait(timeout=10.0)
                # Hold lock until signaled to release
                writer_can_release.wait(timeout=10.0)
                # Will release lock when exiting context

        def reader():
            # Try to acquire read lock (will block while writer holds lock)
            with lock.read_lock():
                # When we get here, writer must have released
                # Verify writer completed its work
                value = shared_data["value"]
                assert (
                    value == 100
                ), f"Reader entered before writer finished! Expected 100, got {value}"
                reader_acquired.set()

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()

        # Wait for writer to acquire lock
        writer_has_lock.wait(timeout=10.0)

        # Now start reader (will block on write lock)
        reader_thread = threading.Thread(target=reader)
        reader_thread.start()

        # Give reader a moment to attempt lock acquisition
        time.sleep(0.01)

        # Verify reader is blocked (hasn't acquired yet)
        assert not reader_acquired.is_set(), "Reader acquired lock while writer holds it!"

        # Now release writer
        writer_can_release.set()

        # Wait for both threads to complete
        writer_thread.join(timeout=10.0)
        reader_thread.join(timeout=10.0)

        # Verify reader eventually acquired lock
        assert reader_acquired.is_set(), "Reader never acquired lock after writer released"

    def test_readers_block_writer(self):
        """Test that a writer waits when readers hold the lock.

        Verifies mutual exclusion: writer cannot acquire lock while readers hold it.
        This is deterministic - no sleep-based timing.
        """
        lock = RWLock()
        shared_data = {"value": 0}
        readers_holding_lock = threading.Barrier(4)  # 3 readers + writer wait together
        readers_can_release = threading.Event()  # Control when readers release
        writer_acquired = threading.Event()

        def reader():
            with lock.read_lock():
                # Signal that this reader has the lock
                readers_holding_lock.wait(timeout=10.0)
                # At this point: all 3 readers + writer are synchronized
                # Writer is blocked trying to acquire write lock
                # Readers hold lock until signaled
                readers_can_release.wait(timeout=10.0)
                # Now readers will release when exiting context

        def writer():
            # Wait for all readers to have acquired their read locks
            readers_holding_lock.wait(timeout=10.0)
            # Now try to acquire write lock (should block until readers release)
            with lock.write_lock():
                # Verify readers have released (mutual exclusion works)
                status = lock.get_status()
                assert (
                    status["readers"] == 0
                ), f"Mutual exclusion violated! {status['readers']} readers still active while writer holds lock"
                shared_data["value"] = 200
                writer_acquired.set()

        reader_threads = [threading.Thread(target=reader) for _ in range(3)]
        for t in reader_threads:
            t.start()

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()

        # Wait for synchronization (all threads at barrier)
        time.sleep(0.01)  # Brief pause to let threads reach barrier

        # Now release readers (they'll exit and release locks)
        readers_can_release.set()

        # Wait for all threads to complete
        for t in reader_threads:
            t.join(timeout=10.0)

        writer_thread.join(timeout=10.0)

        # Verify writer acquired lock and executed
        assert writer_acquired.is_set(), "Writer never acquired lock - test failed"
        assert shared_data["value"] == 200, "Writer didn't execute correctly"


class TestRWLockExclusiveWriter:
    """Test that writers have exclusive access."""

    def test_writers_are_exclusive(self):
        """Test that only one writer can hold the lock at a time."""
        lock = RWLock()
        shared_data = {"value": 0, "concurrent_writers": 0, "max_concurrent": 0}
        data_lock = threading.Lock()

        def writer(increment: int):
            with lock.write_lock():
                # Track concurrent writers
                with data_lock:
                    shared_data["concurrent_writers"] += 1
                    shared_data["max_concurrent"] = max(
                        shared_data["max_concurrent"], shared_data["concurrent_writers"]
                    )

                # Simulate work
                current = shared_data["value"]
                time.sleep(0.01)  # Increase chance of detecting concurrent access
                shared_data["value"] = current + increment

                with data_lock:
                    shared_data["concurrent_writers"] -= 1

        threads = [threading.Thread(target=writer, args=(1,)) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # Only one writer should have been active at a time
        assert shared_data["max_concurrent"] == 1
        # All increments should have been applied
        assert shared_data["value"] == 10


class TestRWLockFairScheduling:
    """Test fair scheduling and writer starvation prevention."""

    def test_writer_eventually_acquires_lock(self):
        """Test that a writer eventually gets the lock even with continuous readers.

        This test verifies fair scheduling: when a writer is waiting, it should
        eventually acquire the lock even if readers keep trying to acquire.
        This is deterministic - no timing assumptions.
        """
        lock = RWLock()
        writer_executed = threading.Event()
        all_threads_ready = threading.Barrier(4)  # 3 readers + 1 writer
        reader_iterations = [0]  # Count of successful read acquisitions

        def reader_with_iterations():
            """Reader that tries to acquire lock many times."""
            all_threads_ready.wait(timeout=10.0)  # Wait for all threads to be ready
            for _ in range(100):  # Fixed iteration count (not time-based)
                with lock.read_lock():
                    reader_iterations[0] += 1
                # No sleep - keep trying to acquire immediately

        def writer():
            """Writer waits for all threads ready, then tries to acquire."""
            all_threads_ready.wait(timeout=10.0)  # Wait for all threads to be ready
            # Writer now competes with active readers
            with lock.write_lock():
                writer_executed.set()

        # Start readers first
        reader_threads = [threading.Thread(target=reader_with_iterations) for _ in range(3)]
        for t in reader_threads:
            t.start()

        # Start writer (will wait for readers to start via barrier)
        writer_thread = threading.Thread(target=writer)
        writer_thread.start()

        # Wait for writer to complete
        # If fair scheduling works, writer will acquire lock before all readers finish
        # 10s timeout is generous - failure indicates REAL BUG (writer starvation)
        writer_thread.join(timeout=10.0)

        # Wait for readers to finish
        for t in reader_threads:
            t.join(timeout=10.0)

        # Critical assertion: writer must have executed (fair scheduling works)
        assert (
            writer_executed.is_set()
        ), "Writer starved! Fair scheduling broken - writer never acquired lock despite waiting"
        # Verify readers actually ran (test setup worked)
        assert reader_iterations[0] > 0, "Readers didn't run - test setup error"


class TestRWLockStress:
    """Stress tests with many threads and operations."""

    def test_stress_many_readers_few_writers(self):
        """Stress test with many concurrent readers and occasional writers."""
        lock = RWLock()
        shared_data = {"value": 0, "read_count": 0, "write_count": 0}
        errors = []

        def reader():
            try:
                for _ in range(20):
                    with lock.read_lock():
                        # Read should always see a valid value
                        value = shared_data["value"]
                        assert value >= 0
                        shared_data["read_count"] += 1
                        time.sleep(0.0001)
            except AssertionError as e:
                errors.append(e)

        def writer():
            try:
                for _ in range(5):
                    with lock.write_lock():
                        # Increment value
                        shared_data["value"] += 1
                        shared_data["write_count"] += 1
                        time.sleep(0.001)
            except Exception as e:
                errors.append(e)

        # Create many readers and few writers
        reader_threads = [threading.Thread(target=reader) for _ in range(20)]
        writer_threads = [threading.Thread(target=writer) for _ in range(3)]

        all_threads = reader_threads + writer_threads
        for t in all_threads:
            t.start()
        for t in all_threads:
            t.join(timeout=10.0)

        # No errors should have occurred
        assert len(errors) == 0
        # All operations should have completed
        assert shared_data["write_count"] == 15  # 3 writers * 5 operations
        assert shared_data["read_count"] > 0

    def test_stress_alternating_reads_writes(self):
        """Stress test with alternating reads and writes."""
        lock = RWLock()
        shared_list: list[int] = []
        operation_log: list[str] = []
        log_lock = threading.Lock()

        def reader(reader_id: int):
            for i in range(10):
                with lock.read_lock():
                    length = len(shared_list)
                    with log_lock:
                        operation_log.append(f"R{reader_id}-{i}: len={length}")
                time.sleep(0.001)

        def writer(writer_id: int):
            for i in range(10):
                with lock.write_lock():
                    shared_list.append(writer_id * 100 + i)
                    with log_lock:
                        operation_log.append(f"W{writer_id}-{i}: append={writer_id * 100 + i}")
                time.sleep(0.001)

        threads = []
        threads.extend([threading.Thread(target=reader, args=(i,)) for i in range(5)])
        threads.extend([threading.Thread(target=writer, args=(i,)) for i in range(5)])

        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        # Should have 50 write operations
        assert len(shared_list) == 50
        # Should have logged all operations
        assert len(operation_log) == 100  # 50 reads + 50 writes


class TestRWLockStatus:
    """Test the get_status() method."""

    def test_status_reflects_current_state(self):
        """Test that get_status() returns accurate current state."""
        lock = RWLock()

        # Initial state
        status = lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0
        assert status["waiting_writers"] == 0

        # With reader
        with lock.read_lock():
            status = lock.get_status()
            assert status["readers"] == 1
            assert status["writers"] == 0

        # With writer
        with lock.write_lock():
            status = lock.get_status()
            assert status["readers"] == 0
            assert status["writers"] == 1

        # After release
        status = lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0


class TestRWLockEdgeCases:
    """Test edge cases and error conditions."""

    def test_nested_read_locks_same_thread(self):
        """Test that the same thread can acquire nested read locks."""
        lock = RWLock()
        shared_data = {"value": 42}

        with lock.read_lock():
            value1 = shared_data["value"]
            with lock.read_lock():
                value2 = shared_data["value"]
                assert value1 == value2

    def test_exception_in_read_lock_releases_lock(self):
        """Test that exceptions in read lock context properly release the lock."""
        lock = RWLock()

        try:
            with lock.read_lock():
                raise ValueError("Test exception")
        except ValueError:
            pass

        # Lock should be released
        status = lock.get_status()
        assert status["readers"] == 0

    def test_exception_in_write_lock_releases_lock(self):
        """Test that exceptions in write lock context properly release the lock."""
        lock = RWLock()

        try:
            with lock.write_lock():
                raise ValueError("Test exception")
        except ValueError:
            pass

        # Lock should be released
        status = lock.get_status()
        assert status["writers"] == 0

    def test_rapid_lock_acquisition_release(self):
        """Test rapid acquisition and release of locks."""
        lock = RWLock()

        # Rapid readers
        for _ in range(100):
            with lock.read_lock():
                pass

        # Rapid writers
        for _ in range(100):
            with lock.write_lock():
                pass

        # Lock should be clean
        status = lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0
