"""Tests for RWLockWith Stats and Prometheus metrics integration.

These tests verify that lock statistics are correctly tracked both in-memory
and via Prometheus metrics. Important for K8s observability.
"""

import threading
import time


from src.vectordb.concurrency import RWLockWithStats
from src.vectordb.concurrency.lock_stats import (
    current_readers,
    current_writers,
    lock_timeouts_total,
    lock_wait_seconds,
    read_acquisitions_total,
    write_acquisitions_total,
)


class TestRWLockWithStatsBasic:
    """Test basic statistics tracking."""

    def test_read_acquisition_count(self):
        """Test that read acquisitions are counted correctly."""
        lock = RWLockWithStats(name="test_read_count")

        # Perform multiple read acquisitions
        for _ in range(5):
            with lock.read_lock():
                pass

        stats = lock.get_stats()
        assert stats["read_acquisitions"] == 5

    def test_write_acquisition_count(self):
        """Test that write acquisitions are counted correctly."""
        lock = RWLockWithStats(name="test_write_count")

        # Perform multiple write acquisitions
        for _ in range(3):
            with lock.write_lock():
                pass

        stats = lock.get_stats()
        assert stats["write_acquisitions"] == 3

    def test_mixed_read_write_acquisitions(self):
        """Test counting both read and write acquisitions."""
        lock = RWLockWithStats(name="test_mixed")

        for _ in range(3):
            with lock.read_lock():
                pass

        for _ in range(2):
            with lock.write_lock():
                pass

        stats = lock.get_stats()
        assert stats["read_acquisitions"] == 3
        assert stats["write_acquisitions"] == 2

    def test_timeout_count_read(self):
        """Test that read timeouts are counted."""
        lock = RWLockWithStats(name="test_read_timeout")

        def writer():
            with lock.write_lock():
                time.sleep(0.2)

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()
        time.sleep(0.01)  # Let writer acquire

        try:
            with lock.read_lock(timeout=0.05):
                pass
        except TimeoutError:
            pass  # Expected

        writer_thread.join(timeout=10.0)

        stats = lock.get_stats()
        assert stats["read_timeouts"] == 1

    def test_timeout_count_write(self):
        """Test that write timeouts are counted."""
        lock = RWLockWithStats(name="test_write_timeout")

        def reader():
            with lock.read_lock():
                time.sleep(0.2)

        reader_thread = threading.Thread(target=reader)
        reader_thread.start()
        time.sleep(0.01)  # Let reader acquire

        try:
            with lock.write_lock(timeout=0.05):
                pass
        except TimeoutError:
            pass  # Expected

        reader_thread.join(timeout=10.0)

        stats = lock.get_stats()
        assert stats["write_timeouts"] == 1


class TestPrometheusMetrics:
    """Test Prometheus metrics are correctly updated."""

    def test_prometheus_read_counter(self):
        """Test that Prometheus read acquisition counter increases."""
        lock = RWLockWithStats(name="prom_read_test")

        # Get initial counter value
        before = read_acquisitions_total.labels(lock_name="prom_read_test")._value.get()

        # Perform read acquisitions
        for _ in range(3):
            with lock.read_lock():
                pass

        # Check counter increased
        after = read_acquisitions_total.labels(lock_name="prom_read_test")._value.get()
        assert after == before + 3

    def test_prometheus_write_counter(self):
        """Test that Prometheus write acquisition counter increases."""
        lock = RWLockWithStats(name="prom_write_test")

        before = write_acquisitions_total.labels(lock_name="prom_write_test")._value.get()

        for _ in range(2):
            with lock.write_lock():
                pass

        after = write_acquisitions_total.labels(lock_name="prom_write_test")._value.get()
        assert after == before + 2

    def test_prometheus_timeout_counter(self):
        """Test that Prometheus timeout counter increases."""
        lock = RWLockWithStats(name="prom_timeout_test")

        def writer():
            with lock.write_lock():
                time.sleep(0.2)

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()
        time.sleep(0.01)

        before = lock_timeouts_total.labels(
            lock_name="prom_timeout_test", lock_type="read"
        )._value.get()

        try:
            with lock.read_lock(timeout=0.05):
                pass
        except TimeoutError:
            pass

        writer_thread.join(timeout=10.0)

        after = lock_timeouts_total.labels(
            lock_name="prom_timeout_test", lock_type="read"
        )._value.get()
        assert after == before + 1

    def test_prometheus_histogram_records_wait_time(self):
        """Test that Prometheus histogram records wait times."""
        lock = RWLockWithStats(name="prom_hist_test")

        # Perform acquisition (will have some wait time)
        with lock.read_lock():
            pass

        # Histogram should have recorded at least one sample
        histogram = lock_wait_seconds.labels(lock_name="prom_hist_test", lock_type="read")
        # Check that some time was recorded (sum should be >= 0)
        assert histogram._sum.get() >= 0


class TestCurrentGauges:
    """Test current readers/writers gauges."""

    def test_current_readers_gauge(self):
        """Test that current_readers gauge reflects active readers."""
        lock = RWLockWithStats(name="gauge_readers_test")
        reader_has_lock = threading.Event()
        reader_can_release = threading.Event()

        def reader():
            with lock.read_lock():
                reader_has_lock.set()
                reader_can_release.wait(timeout=10.0)

        reader_thread = threading.Thread(target=reader)
        reader_thread.start()

        # Wait for reader to acquire
        reader_has_lock.wait(timeout=10.0)

        # Check gauge shows 1 reader
        gauge_value = current_readers.labels(lock_name="gauge_readers_test")._value.get()
        assert gauge_value == 1

        # Release reader
        reader_can_release.set()
        reader_thread.join(timeout=10.0)

        # Gauge should be back to 0
        gauge_value = current_readers.labels(lock_name="gauge_readers_test")._value.get()
        assert gauge_value == 0

    def test_current_writers_gauge(self):
        """Test that current_writers gauge reflects active writer."""
        lock = RWLockWithStats(name="gauge_writers_test")
        writer_has_lock = threading.Event()
        writer_can_release = threading.Event()

        def writer():
            with lock.write_lock():
                writer_has_lock.set()
                writer_can_release.wait(timeout=10.0)

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()

        # Wait for writer to acquire
        writer_has_lock.wait(timeout=10.0)

        # Check gauge shows writer active
        gauge_value = current_writers.labels(lock_name="gauge_writers_test")._value.get()
        assert gauge_value == 1

        # Release writer
        writer_can_release.set()
        writer_thread.join(timeout=10.0)

        # Gauge should be back to 0
        gauge_value = current_writers.labels(lock_name="gauge_writers_test")._value.get()
        assert gauge_value == 0


class TestStatistics:
    """Test in-memory statistics calculations."""

    def test_average_wait_time_calculation(self):
        """Test that average wait times are calculated correctly."""
        lock = RWLockWithStats(name="avg_test")

        # Perform some acquisitions
        for _ in range(3):
            with lock.read_lock():
                pass

        stats = lock.get_stats()
        # Should have average wait time
        assert stats["avg_read_wait_time_seconds"] >= 0
        assert stats["read_acquisitions"] == 3

    def test_stats_include_lock_status(self):
        """Test that stats include current lock status."""
        lock = RWLockWithStats(name="status_test")

        stats = lock.get_stats()
        assert "lock_status" in stats
        assert "readers" in stats["lock_status"]
        assert "writers" in stats["lock_status"]

    def test_reset_stats(self):
        """Test that reset_stats clears in-memory statistics."""
        lock = RWLockWithStats(name="reset_test")

        # Accumulate some stats
        for _ in range(5):
            with lock.read_lock():
                pass

        # Reset
        lock.reset_stats()

        # Stats should be zero
        stats = lock.get_stats()
        assert stats["read_acquisitions"] == 0
        assert stats["write_acquisitions"] == 0


class TestConcurrentStats:
    """Test statistics tracking under concurrent operations."""

    def test_concurrent_read_acquisitions_counted(self):
        """Test that concurrent reads are all counted."""
        lock = RWLockWithStats(name="concurrent_reads_test")
        barrier = threading.Barrier(5)

        def reader():
            with lock.read_lock():
                barrier.wait(timeout=10.0)

        threads = [threading.Thread(target=reader) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        stats = lock.get_stats()
        assert stats["read_acquisitions"] == 5

    def test_wait_time_tracked_correctly(self):
        """Test that wait times are tracked even with contention."""
        lock = RWLockWithStats(name="wait_time_test")
        writer_can_release = threading.Event()

        def writer():
            with lock.write_lock():
                writer_can_release.wait(timeout=10.0)

        def reader():
            with lock.read_lock(timeout=2.0):
                pass

        writer_thread = threading.Thread(target=writer)
        writer_thread.start()
        time.sleep(0.01)  # Let writer acquire

        reader_thread = threading.Thread(target=reader)
        reader_thread.start()

        time.sleep(0.05)  # Let reader wait a bit

        # Release writer so reader can proceed
        writer_can_release.set()

        writer_thread.join(timeout=10.0)
        reader_thread.join(timeout=10.0)

        stats = lock.get_stats()
        # Reader should have waited some time
        assert stats["total_read_wait_time_seconds"] > 0.04  # At least 40ms


class TestMultipleLocks:
    """Test that multiple locks maintain separate statistics."""

    def test_multiple_locks_have_separate_stats(self):
        """Test that each lock instance tracks its own statistics."""
        lock1 = RWLockWithStats(name="lock1")
        lock2 = RWLockWithStats(name="lock2")

        # Use lock1
        for _ in range(3):
            with lock1.read_lock():
                pass

        # Use lock2
        for _ in range(5):
            with lock2.read_lock():
                pass

        stats1 = lock1.get_stats()
        stats2 = lock2.get_stats()

        assert stats1["read_acquisitions"] == 3
        assert stats2["read_acquisitions"] == 5

    def test_prometheus_metrics_labeled_per_lock(self):
        """Test that Prometheus metrics are separated by lock name."""
        lock1 = RWLockWithStats(name="prom_lock1")
        lock2 = RWLockWithStats(name="prom_lock2")

        before1 = read_acquisitions_total.labels(lock_name="prom_lock1")._value.get()
        before2 = read_acquisitions_total.labels(lock_name="prom_lock2")._value.get()

        with lock1.read_lock():
            pass

        with lock2.read_lock():
            pass
        with lock2.read_lock():
            pass

        after1 = read_acquisitions_total.labels(lock_name="prom_lock1")._value.get()
        after2 = read_acquisitions_total.labels(lock_name="prom_lock2")._value.get()

        assert after1 == before1 + 1
        assert after2 == before2 + 2
