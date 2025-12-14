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
                reader_count.wait(timeout=2.0)
                results.append(shared_data["value"])
                time.sleep(0.01)  # Hold lock briefly

        threads = [threading.Thread(target=reader) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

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
                start_barrier.wait(timeout=2.0)  # Wait for all readers to acquire lock
                status = lock.get_status()
                with max_readers_lock:
                    max_readers = max(max_readers, status["readers"])
                end_barrier.wait(timeout=2.0)  # Keep lock held until all sampled

        threads = [threading.Thread(target=reader) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        # Should have seen up to 10 concurrent readers
        assert max_readers == 10


class TestRWLockMutualExclusion:
    """Test mutual exclusion between readers and writers."""

    def test_writer_blocks_readers(self):
        """Test that readers wait when a writer holds the lock."""
        lock = RWLock()
        shared_data = {"value": 0}
        writer_started = threading.Event()
        reader_blocked = threading.Event()
        writer_finished = threading.Event()

        def writer():
            with lock.write_lock():
                writer_started.set()
                shared_data["value"] = 100
                time.sleep(0.1)  # Hold lock to ensure reader tries to acquire
            writer_finished.set()

        def reader():
            writer_started.wait(timeout=2.0)  # Wait for writer to start
            reader_blocked.set()
            with lock.read_lock():
                # Should only enter after writer finishes
                assert writer_finished.is_set()
                value = shared_data["value"]
                assert value == 100

        writer_thread = threading.Thread(target=writer)
        reader_thread = threading.Thread(target=reader)

        writer_thread.start()
        reader_thread.start()

        writer_thread.join(timeout=5.0)
        reader_thread.join(timeout=5.0)

        assert writer_finished.is_set()

    def test_readers_block_writer(self):
        """Test that a writer waits when readers hold the lock."""
        lock = RWLock()
        shared_data = {"value": 0}
        readers_ready = threading.Barrier(3)  # Only for readers
        readers_started = threading.Event()  # Signal to writer
        writer_tried = threading.Event()  # Track when writer attempts lock
        writer_executed = threading.Event()

        def reader():
            with lock.read_lock():
                readers_ready.wait(timeout=2.0)  # Wait for all readers
                readers_started.set()  # Signal that readers have started
                time.sleep(0.15)  # Hold lock to ensure writer tries to acquire

        def writer():
            readers_started.wait(timeout=2.0)  # Wait for readers to start
            time.sleep(0.05)  # Give readers time to hold lock
            writer_tried.set()
            with lock.write_lock():
                # Should only enter after all readers finish
                # Verify readers are no longer holding the lock
                status = lock.get_status()
                assert status["readers"] == 0
                shared_data["value"] = 200
                writer_executed.set()

        reader_threads = [threading.Thread(target=reader) for _ in range(3)]
        writer_thread = threading.Thread(target=writer)

        for t in reader_threads:
            t.start()
        writer_thread.start()

        # Wait for writer to attempt acquiring lock
        writer_tried.wait(timeout=2.0)

        for t in reader_threads:
            t.join(timeout=5.0)

        writer_thread.join(timeout=5.0)

        assert writer_executed.is_set()
        assert shared_data["value"] == 200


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
            t.join(timeout=5.0)

        # Only one writer should have been active at a time
        assert shared_data["max_concurrent"] == 1
        # All increments should have been applied
        assert shared_data["value"] == 10


class TestRWLockFairScheduling:
    """Test fair scheduling and writer starvation prevention."""

    def test_writer_eventually_acquires_lock(self):
        """Test that a writer eventually gets the lock even with continuous readers."""
        lock = RWLock()
        writer_executed = threading.Event()
        reader_count = [0]
        stop_readers = threading.Event()

        def continuous_reader():
            """Reader that keeps acquiring the lock until stopped."""
            while not stop_readers.is_set():
                with lock.read_lock():
                    reader_count[0] += 1
                    time.sleep(0.001)

        def writer():
            time.sleep(0.05)  # Let readers start first
            with lock.write_lock():
                writer_executed.set()

        # Start continuous readers
        reader_threads = [threading.Thread(target=continuous_reader) for _ in range(3)]
        for t in reader_threads:
            t.start()

        # Start writer (should eventually execute despite continuous readers)
        writer_thread = threading.Thread(target=writer)
        writer_thread.start()

        # Wait for writer to complete (with timeout to detect starvation)
        writer_thread.join(timeout=2.0)

        # Stop readers
        stop_readers.set()
        for t in reader_threads:
            t.join(timeout=2.0)

        # Writer should have executed (not starved)
        assert writer_executed.is_set()
        assert reader_count[0] > 0  # Readers did run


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
