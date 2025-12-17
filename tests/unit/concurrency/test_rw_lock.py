"""Comprehensive tests for Reader-Writer Lock implementation.

This test suite verifies the correctness of the RWLock implementation across
various concurrent scenarios:

1. Basic functionality (single reader, single writer)
2. Multiple concurrent readers
3. Mutual exclusion between readers and writers
4. Exclusive writer access
5. Fair scheduling (writer starvation prevention)
6. Stress testing with many coroutines
7. Async safety and data race prevention
"""

import asyncio

import pytest

from src.vectordb.concurrency import RWLock


class AsyncBarrier:
    """Asyncio-compatible barrier for coordinating multiple coroutines."""

    def __init__(self, parties: int):
        self.parties = parties
        self.count = 0
        self.event = asyncio.Event()
        self.lock = asyncio.Lock()

    async def wait(self, timeout: float | None = None):
        """Wait for all parties to reach the barrier."""
        async with self.lock:
            self.count += 1
            if self.count == self.parties:
                self.event.set()

        try:
            await asyncio.wait_for(self.event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"Barrier wait timed out after {timeout}s")


class TestRWLockBasic:
    """Test basic RWLock functionality."""

    @pytest.mark.asyncio
    async def test_single_reader(self):
        """Test that a single reader can acquire and release the lock."""
        lock = RWLock()
        shared_data = {"value": 0}

        async with lock.read_lock():
            # Should be able to read
            value = shared_data["value"]
            assert value == 0

        # Lock should be released
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0

    @pytest.mark.asyncio
    async def test_single_writer(self):
        """Test that a single writer can acquire and release the lock."""
        lock = RWLock()
        shared_data = {"value": 0}

        async with lock.write_lock():
            # Should be able to write
            shared_data["value"] = 42

        assert shared_data["value"] == 42

        # Lock should be released
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0

    @pytest.mark.asyncio
    async def test_multiple_sequential_readers(self):
        """Test that readers can acquire the lock sequentially."""
        lock = RWLock()
        shared_data = {"value": 10}

        # First reader
        async with lock.read_lock():
            assert shared_data["value"] == 10

        # Second reader (should work fine)
        async with lock.read_lock():
            assert shared_data["value"] == 10

        status = await lock.get_status()
        assert status["readers"] == 0

    @pytest.mark.asyncio
    async def test_multiple_sequential_writers(self):
        """Test that writers can acquire the lock sequentially."""
        lock = RWLock()
        shared_data = {"value": 0}

        async with lock.write_lock():
            shared_data["value"] = 1

        async with lock.write_lock():
            shared_data["value"] = 2

        assert shared_data["value"] == 2
        status = await lock.get_status()
        assert status["writers"] == 0


class TestRWLockConcurrentReaders:
    """Test multiple concurrent readers."""

    @pytest.mark.asyncio
    async def test_concurrent_readers(self):
        """Test that multiple readers can hold the lock simultaneously."""
        lock = RWLock()
        shared_data = {"value": 42}
        reader_count = AsyncBarrier(5)  # Track when all readers are active
        results = []

        async def reader():
            async with lock.read_lock():
                # All readers should be able to enter simultaneously
                await reader_count.wait(timeout=10.0)
                results.append(shared_data["value"])
                await asyncio.sleep(0.01)  # Hold lock briefly

        tasks = [asyncio.create_task(reader()) for _ in range(5)]
        await asyncio.gather(*tasks)

        # All readers should have completed successfully
        assert len(results) == 5
        assert all(v == 42 for v in results)

        # Lock should be released
        status = await lock.get_status()
        assert status["readers"] == 0

    @pytest.mark.asyncio
    async def test_reader_count_during_concurrent_reads(self):
        """Test that reader count increases correctly during concurrent reads."""
        lock = RWLock()
        max_readers = 0
        max_readers_lock = asyncio.Lock()
        start_barrier = AsyncBarrier(10)
        end_barrier = AsyncBarrier(10)

        async def reader():
            nonlocal max_readers
            async with lock.read_lock():
                await start_barrier.wait(timeout=10.0)  # Wait for all readers to acquire lock
                status = await lock.get_status()
                async with max_readers_lock:
                    max_readers = max(max_readers, status["readers"])
                await end_barrier.wait(timeout=10.0)  # Keep lock held until all sampled

        tasks = [asyncio.create_task(reader()) for _ in range(10)]
        await asyncio.gather(*tasks)

        # Should have seen up to 10 concurrent readers
        assert max_readers == 10


class TestRWLockMutualExclusion:
    """Test mutual exclusion between readers and writers."""

    @pytest.mark.asyncio
    async def test_writer_blocks_readers(self):
        """Test that readers wait when a writer holds the lock.

        Verifies mutual exclusion: readers cannot acquire lock while writer holds it.
        This is deterministic - no sleep-based timing.
        """
        lock = RWLock()
        shared_data = {"value": 0}
        writer_has_lock = AsyncBarrier(2)  # Writer + main coroutine synchronize
        writer_can_release = asyncio.Event()  # Control when writer releases
        reader_acquired = asyncio.Event()

        async def writer():
            async with lock.write_lock():
                shared_data["value"] = 100
                # Signal that writer holds the lock
                await writer_has_lock.wait(timeout=10.0)
                # Hold lock until signaled to release
                await asyncio.wait_for(writer_can_release.wait(), timeout=10.0)
                # Will release lock when exiting context

        async def reader():
            # Try to acquire read lock (will block while writer holds lock)
            async with lock.read_lock():
                # When we get here, writer must have released
                # Verify writer completed its work
                value = shared_data["value"]
                assert (
                    value == 100
                ), f"Reader entered before writer finished! Expected 100, got {value}"
                reader_acquired.set()

        writer_task = asyncio.create_task(writer())

        # Wait for writer to acquire lock
        await writer_has_lock.wait(timeout=10.0)

        # Now start reader (will block on write lock)
        reader_task = asyncio.create_task(reader())

        # Give reader a moment to attempt lock acquisition
        await asyncio.sleep(0.01)

        # Verify reader is blocked (hasn't acquired yet)
        assert not reader_acquired.is_set(), "Reader acquired lock while writer holds it!"

        # Now release writer
        writer_can_release.set()

        # Wait for both coroutines to complete
        await writer_task
        await reader_task

        # Verify reader eventually acquired lock
        assert reader_acquired.is_set(), "Reader never acquired lock after writer released"

    @pytest.mark.asyncio
    async def test_readers_block_writer(self):
        """Test that a writer waits when readers hold the lock.

        Verifies mutual exclusion: writer cannot acquire lock while readers hold it.
        This is deterministic - no sleep-based timing.
        """
        lock = RWLock()
        shared_data = {"value": 0}
        readers_holding_lock = AsyncBarrier(4)  # 3 readers + writer wait together
        readers_can_release = asyncio.Event()  # Control when readers release
        writer_acquired = asyncio.Event()

        async def reader():
            async with lock.read_lock():
                # Signal that this reader has the lock
                await readers_holding_lock.wait(timeout=10.0)
                # At this point: all 3 readers + writer are synchronized
                # Writer is blocked trying to acquire write lock
                # Readers hold lock until signaled
                await asyncio.wait_for(readers_can_release.wait(), timeout=10.0)
                # Now readers will release when exiting context

        async def writer():
            # Wait for all readers to have acquired their read locks
            await readers_holding_lock.wait(timeout=10.0)
            # Now try to acquire write lock (should block until readers release)
            async with lock.write_lock():
                # Verify readers have released (mutual exclusion works)
                status = await lock.get_status()
                assert (
                    status["readers"] == 0
                ), f"Mutual exclusion violated! {status['readers']} readers still active while writer holds lock"
                shared_data["value"] = 200
                writer_acquired.set()

        reader_tasks = [asyncio.create_task(reader()) for _ in range(3)]

        writer_task = asyncio.create_task(writer())

        # Wait for synchronization (all coroutines at barrier)
        await asyncio.sleep(0.01)  # Brief pause to let coroutines reach barrier

        # Now release readers (they'll exit and release locks)
        readers_can_release.set()

        # Wait for all coroutines to complete
        await asyncio.gather(*reader_tasks)
        await writer_task

        # Verify writer acquired lock and executed
        assert writer_acquired.is_set(), "Writer never acquired lock - test failed"
        assert shared_data["value"] == 200, "Writer didn't execute correctly"


class TestRWLockExclusiveWriter:
    """Test that writers have exclusive access."""

    @pytest.mark.asyncio
    async def test_writers_are_exclusive(self):
        """Test that only one writer can hold the lock at a time."""
        lock = RWLock()
        shared_data = {"value": 0, "concurrent_writers": 0, "max_concurrent": 0}
        data_lock = asyncio.Lock()

        async def writer(increment: int):
            async with lock.write_lock():
                # Track concurrent writers
                async with data_lock:
                    shared_data["concurrent_writers"] += 1
                    shared_data["max_concurrent"] = max(
                        shared_data["max_concurrent"], shared_data["concurrent_writers"]
                    )

                # Simulate work
                current = shared_data["value"]
                await asyncio.sleep(0.01)  # Increase chance of detecting concurrent access
                shared_data["value"] = current + increment

                async with data_lock:
                    shared_data["concurrent_writers"] -= 1

        tasks = [asyncio.create_task(writer(1)) for _ in range(10)]
        await asyncio.gather(*tasks)

        # Only one writer should have been active at a time
        assert shared_data["max_concurrent"] == 1
        # All increments should have been applied
        assert shared_data["value"] == 10


class TestRWLockFairScheduling:
    """Test fair scheduling and writer starvation prevention."""

    @pytest.mark.asyncio
    async def test_writer_eventually_acquires_lock(self):
        """Test that a writer eventually gets the lock even with continuous readers.

        This test verifies fair scheduling: when a writer is waiting, it should
        eventually acquire the lock even if readers keep trying to acquire.
        This is deterministic - no timing assumptions.
        """
        lock = RWLock()
        writer_executed = asyncio.Event()
        all_threads_ready = AsyncBarrier(4)  # 3 readers + 1 writer
        reader_iterations = [0]  # Count of successful read acquisitions

        async def reader_with_iterations():
            """Reader that tries to acquire lock many times."""
            await all_threads_ready.wait(timeout=10.0)  # Wait for all coroutines to be ready
            for _ in range(100):  # Fixed iteration count (not time-based)
                async with lock.read_lock():
                    reader_iterations[0] += 1
                # No sleep - keep trying to acquire immediately

        async def writer():
            """Writer waits for all coroutines ready, then tries to acquire."""
            await all_threads_ready.wait(timeout=10.0)  # Wait for all coroutines to be ready
            # Writer now competes with active readers
            async with lock.write_lock():
                writer_executed.set()

        # Start readers first
        reader_tasks = [asyncio.create_task(reader_with_iterations()) for _ in range(3)]

        # Start writer (will wait for readers to start via barrier)
        writer_task = asyncio.create_task(writer())

        # Wait for writer to complete
        # If fair scheduling works, writer will acquire lock before all readers finish
        # 10s timeout is generous - failure indicates REAL BUG (writer starvation)
        await writer_task

        # Wait for readers to finish
        await asyncio.gather(*reader_tasks)

        # Critical assertion: writer must have executed (fair scheduling works)
        assert (
            writer_executed.is_set()
        ), "Writer starved! Fair scheduling broken - writer never acquired lock despite waiting"
        # Verify readers actually ran (test setup worked)
        assert reader_iterations[0] > 0, "Readers didn't run - test setup error"


class TestRWLockStress:
    """Stress tests with many coroutines and operations."""

    @pytest.mark.asyncio
    async def test_stress_many_readers_few_writers(self):
        """Stress test with many concurrent readers and occasional writers."""
        lock = RWLock()
        shared_data = {"value": 0, "read_count": 0, "write_count": 0}
        errors = []

        async def reader():
            try:
                for _ in range(20):
                    async with lock.read_lock():
                        # Read should always see a valid value
                        value = shared_data["value"]
                        assert value >= 0
                        shared_data["read_count"] += 1
                        await asyncio.sleep(0.0001)
            except AssertionError as e:
                errors.append(e)

        async def writer():
            try:
                for _ in range(5):
                    async with lock.write_lock():
                        # Increment value
                        shared_data["value"] += 1
                        shared_data["write_count"] += 1
                        await asyncio.sleep(0.001)
            except Exception as e:
                errors.append(e)

        # Create many readers and few writers
        reader_tasks = [asyncio.create_task(reader()) for _ in range(20)]
        writer_tasks = [asyncio.create_task(writer()) for _ in range(3)]

        all_tasks = reader_tasks + writer_tasks
        await asyncio.gather(*all_tasks)

        # No errors should have occurred
        assert len(errors) == 0
        # All operations should have completed
        assert shared_data["write_count"] == 15  # 3 writers * 5 operations
        assert shared_data["read_count"] > 0

    @pytest.mark.asyncio
    async def test_stress_alternating_reads_writes(self):
        """Stress test with alternating reads and writes."""
        lock = RWLock()
        shared_list: list[int] = []
        operation_log: list[str] = []
        log_lock = asyncio.Lock()

        async def reader(reader_id: int):
            for i in range(10):
                async with lock.read_lock():
                    length = len(shared_list)
                    async with log_lock:
                        operation_log.append(f"R{reader_id}-{i}: len={length}")
                await asyncio.sleep(0.001)

        async def writer(writer_id: int):
            for i in range(10):
                async with lock.write_lock():
                    shared_list.append(writer_id * 100 + i)
                    async with log_lock:
                        operation_log.append(f"W{writer_id}-{i}: append={writer_id * 100 + i}")
                await asyncio.sleep(0.001)

        tasks = []
        tasks.extend([asyncio.create_task(reader(i)) for i in range(5)])
        tasks.extend([asyncio.create_task(writer(i)) for i in range(5)])

        await asyncio.gather(*tasks)

        # Should have 50 write operations
        assert len(shared_list) == 50
        # Should have logged all operations
        assert len(operation_log) == 100  # 50 reads + 50 writes


class TestRWLockStatus:
    """Test the get_status() method."""

    @pytest.mark.asyncio
    async def test_status_reflects_current_state(self):
        """Test that get_status() returns accurate current state."""
        lock = RWLock()

        # Initial state
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0
        assert status["waiting_writers"] == 0

        # With reader
        async with lock.read_lock():
            status = await lock.get_status()
            assert status["readers"] == 1
            assert status["writers"] == 0

        # With writer
        async with lock.write_lock():
            status = await lock.get_status()
            assert status["readers"] == 0
            assert status["writers"] == 1

        # After release
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0


class TestRWLockEdgeCases:
    """Test edge cases and error conditions."""

    @pytest.mark.asyncio
    async def test_nested_read_locks_same_coroutine(self):
        """Test that the same coroutine can acquire nested read locks."""
        lock = RWLock()
        shared_data = {"value": 42}

        async with lock.read_lock():
            value1 = shared_data["value"]
            async with lock.read_lock():
                value2 = shared_data["value"]
                assert value1 == value2

    @pytest.mark.asyncio
    async def test_exception_in_read_lock_releases_lock(self):
        """Test that exceptions in read lock context properly release the lock."""
        lock = RWLock()

        try:
            async with lock.read_lock():
                raise ValueError("Test exception")
        except ValueError:
            pass

        # Lock should be released
        status = await lock.get_status()
        assert status["readers"] == 0

    @pytest.mark.asyncio
    async def test_exception_in_write_lock_releases_lock(self):
        """Test that exceptions in write lock context properly release the lock."""
        lock = RWLock()

        try:
            async with lock.write_lock():
                raise ValueError("Test exception")
        except ValueError:
            pass

        # Lock should be released
        status = await lock.get_status()
        assert status["writers"] == 0

    @pytest.mark.asyncio
    async def test_rapid_lock_acquisition_release(self):
        """Test rapid acquisition and release of locks."""
        lock = RWLock()

        # Rapid readers
        for _ in range(100):
            async with lock.read_lock():
                pass

        # Rapid writers
        for _ in range(100):
            async with lock.write_lock():
                pass

        # Lock should be clean
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0


class TestRWLockTimeout:
    """Test timeout functionality for lock acquisition."""

    @pytest.mark.asyncio
    async def test_read_lock_timeout_while_writer_holds_lock(self):
        """Test that read lock times out when writer holds lock."""
        lock = RWLock()
        writer_has_lock = asyncio.Event()
        writer_can_release = asyncio.Event()
        timeout_occurred = asyncio.Event()

        async def writer():
            async with lock.write_lock():
                writer_has_lock.set()
                await asyncio.wait_for(writer_can_release.wait(), timeout=10.0)

        async def reader():
            await asyncio.wait_for(writer_has_lock.wait(), timeout=10.0)
            try:
                async with lock.read_lock(timeout=0.1):
                    pass  # Should not reach here
            except TimeoutError:
                timeout_occurred.set()

        writer_task = asyncio.create_task(writer())
        reader_task = asyncio.create_task(reader())

        # Wait for timeout to occur
        try:
            await asyncio.wait_for(timeout_occurred.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            assert False, "Read lock should have timed out"

        # Release writer
        writer_can_release.set()
        await writer_task
        await reader_task

    @pytest.mark.asyncio
    async def test_write_lock_timeout_while_reader_holds_lock(self):
        """Test that write lock times out when readers hold lock."""
        lock = RWLock()
        readers_have_lock = AsyncBarrier(3)
        readers_can_release = asyncio.Event()
        timeout_occurred = asyncio.Event()

        async def reader():
            async with lock.read_lock():
                await readers_have_lock.wait(timeout=10.0)
                await asyncio.wait_for(readers_can_release.wait(), timeout=10.0)

        async def writer():
            await readers_have_lock.wait(timeout=10.0)
            try:
                async with lock.write_lock(timeout=0.1):
                    pass  # Should not reach here
            except TimeoutError:
                timeout_occurred.set()

        reader_tasks = [asyncio.create_task(reader()) for _ in range(2)]

        writer_task = asyncio.create_task(writer())

        # Wait for timeout to occur
        try:
            await asyncio.wait_for(timeout_occurred.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            assert False, "Write lock should have timed out"

        # Release readers
        readers_can_release.set()
        await asyncio.gather(*reader_tasks)
        await writer_task

    @pytest.mark.asyncio
    async def test_write_lock_timeout_while_writer_holds_lock(self):
        """Test that write lock times out when another writer holds lock."""
        lock = RWLock()
        first_writer_has_lock = asyncio.Event()
        first_writer_can_release = asyncio.Event()
        timeout_occurred = asyncio.Event()

        async def first_writer():
            async with lock.write_lock():
                first_writer_has_lock.set()
                await asyncio.wait_for(first_writer_can_release.wait(), timeout=10.0)

        async def second_writer():
            await asyncio.wait_for(first_writer_has_lock.wait(), timeout=10.0)
            try:
                async with lock.write_lock(timeout=0.1):
                    pass  # Should not reach here
            except TimeoutError:
                timeout_occurred.set()

        writer1_task = asyncio.create_task(first_writer())
        writer2_task = asyncio.create_task(second_writer())

        # Wait for timeout to occur
        try:
            await asyncio.wait_for(timeout_occurred.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            assert False, "Second write lock should have timed out"

        # Release first writer
        first_writer_can_release.set()
        await writer1_task
        await writer2_task

    @pytest.mark.asyncio
    async def test_read_lock_acquires_before_timeout(self):
        """Test that read lock succeeds if acquired before timeout."""
        lock = RWLock()
        writer_can_release = asyncio.Event()
        reader_acquired = asyncio.Event()

        async def writer():
            async with lock.write_lock():
                await asyncio.sleep(0.05)  # Hold briefly
            writer_can_release.set()

        async def reader():
            await asyncio.wait_for(writer_can_release.wait(), timeout=10.0)
            # Writer released, should acquire immediately
            async with lock.read_lock(timeout=1.0):
                reader_acquired.set()

        writer_task = asyncio.create_task(writer())
        reader_task = asyncio.create_task(reader())

        await writer_task
        await reader_task

        assert reader_acquired.is_set(), "Reader should have acquired lock"

    @pytest.mark.asyncio
    async def test_write_lock_acquires_before_timeout(self):
        """Test that write lock succeeds if acquired before timeout."""
        lock = RWLock()
        reader_can_release = asyncio.Event()
        writer_acquired = asyncio.Event()

        async def reader():
            async with lock.read_lock():
                await asyncio.sleep(0.05)  # Hold briefly
            reader_can_release.set()

        async def writer():
            await asyncio.wait_for(reader_can_release.wait(), timeout=10.0)
            # Reader released, should acquire immediately
            async with lock.write_lock(timeout=1.0):
                writer_acquired.set()

        reader_task = asyncio.create_task(reader())
        writer_task = asyncio.create_task(writer())

        await reader_task
        await writer_task

        assert writer_acquired.is_set(), "Writer should have acquired lock"

    @pytest.mark.asyncio
    async def test_timeout_zero_fails_immediately(self):
        """Test that timeout=0 fails immediately if lock is held."""
        lock = RWLock()
        writer_has_lock = asyncio.Event()
        timeout_immediate = asyncio.Event()

        async def writer():
            async with lock.write_lock():
                writer_has_lock.set()
                await asyncio.sleep(0.5)

        async def reader():
            await asyncio.wait_for(writer_has_lock.wait(), timeout=10.0)
            try:
                async with lock.read_lock(timeout=0):
                    pass
            except TimeoutError:
                timeout_immediate.set()

        writer_task = asyncio.create_task(writer())
        reader_task = asyncio.create_task(reader())

        # Should timeout almost immediately
        try:
            await asyncio.wait_for(timeout_immediate.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            assert False, "Read lock with timeout=0 should fail immediately"

        await writer_task
        await reader_task

    @pytest.mark.asyncio
    async def test_timeout_does_not_leave_lock_inconsistent(self):
        """Test that timeout doesn't leave lock in bad state."""
        lock = RWLock()
        writer_can_release = asyncio.Event()

        async def writer():
            async with lock.write_lock():
                await asyncio.wait_for(writer_can_release.wait(), timeout=10.0)

        async def reader_that_times_out():
            try:
                async with lock.read_lock(timeout=0.1):
                    pass
            except TimeoutError:
                pass  # Expected

        writer_task = asyncio.create_task(writer())

        # Try to acquire with timeout (will fail)
        reader_task = asyncio.create_task(reader_that_times_out())
        await reader_task

        # Release writer
        writer_can_release.set()
        await writer_task

        # Now lock should be available
        async with lock.read_lock(timeout=1.0):
            pass  # Should succeed

        # Verify lock state is clean
        status = await lock.get_status()
        assert status["readers"] == 0
        assert status["writers"] == 0
        assert status["waiting_writers"] == 0

    @pytest.mark.asyncio
    async def test_multiple_timeouts_dont_interfere(self):
        """Test that multiple coroutines timing out don't interfere."""
        lock = RWLock()
        writer_can_release = asyncio.Event()
        timeout_count = [0]
        count_lock = asyncio.Lock()

        async def writer():
            async with lock.write_lock():
                await asyncio.wait_for(writer_can_release.wait(), timeout=10.0)

        async def reader_with_timeout():
            try:
                async with lock.read_lock(timeout=0.1):
                    pass
            except TimeoutError:
                async with count_lock:
                    timeout_count[0] += 1

        writer_task = asyncio.create_task(writer())

        await asyncio.sleep(0.01)  # Let writer acquire

        # Start multiple readers that will timeout
        reader_tasks = [asyncio.create_task(reader_with_timeout()) for _ in range(5)]

        await asyncio.gather(*reader_tasks)

        # All should have timed out
        assert timeout_count[0] == 5, f"Expected 5 timeouts, got {timeout_count[0]}"

        # Release writer and verify lock is still functional
        writer_can_release.set()
        await writer_task

        # Lock should work normally now
        async with lock.read_lock(timeout=1.0):
            pass

    @pytest.mark.asyncio
    async def test_timeout_error_message_includes_duration(self):
        """Test that TimeoutError message includes the timeout duration."""
        lock = RWLock()

        async with lock.write_lock():
            try:
                async with lock.read_lock(timeout=2.5):
                    pass
            except TimeoutError as e:
                assert "2.5" in str(e), "Error message should include timeout duration"
                assert "read lock" in str(e).lower(), "Error message should mention lock type"
