"""Integration tests for distributed writes through Raft.

This test suite verifies the complete write coordinator flow:
- Leader accepts writes and replicates through Raft
- State machine applies entries to all nodes
- Data is consistent across the cluster
"""

import asyncio
import sys
from pathlib import Path

import pytest

# Add src to path for imports
src_path = str(Path(__file__).parent.parent.parent / "src")
if src_path not in sys.path:
    sys.path.insert(0, src_path)

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig  # noqa: E402
from vectordb.clustering.raft_node import RaftNode  # noqa: E402
from vectordb.clustering.raft_state import LogEntry  # noqa: E402
from vectordb.clustering.raft_write_coordinator import (  # noqa: E402
    NotLeaderError,
    RaftWriteCoordinator,
)


@pytest.fixture
def three_node_cluster_config():
    """Create configuration for a 3-node cluster."""
    nodes = [
        RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
        RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
        RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
    ]
    return nodes


@pytest.fixture
def node_1_config(three_node_cluster_config):
    """Configuration for node 1."""
    return RaftClusterConfig(node_id="node-1", nodes=three_node_cluster_config)


@pytest.fixture
def single_node_config():
    """Create configuration for a single-node cluster (for testing without replication)."""
    nodes = [
        RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
    ]
    return RaftClusterConfig(node_id="node-1", nodes=nodes)


async def start_auto_commit(node: RaftNode):
    """Start background task that auto-commits entries (simulates heartbeat responses)."""

    async def auto_commit():
        while await node.is_leader():
            await asyncio.sleep(0.01)
            await node._update_commit_index()

    return asyncio.create_task(auto_commit())


class TestDistributedWrites:
    """Test distributed write operations through Raft."""

    async def test_write_and_apply_to_state_machine(self, single_node_config):
        """Test that writes are applied to state machine after commit."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        # Track applied entries
        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write through coordinator
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={"chunk_id": "chunk-1", "content": "test"},
                )

                assert result["success"] is True

                # Wait a bit for state machine application
                await asyncio.sleep(0.1)

                # Entry should be applied to state machine
                assert len(applied_entries) == 1
                assert applied_entries[0].command_type == "create_chunk"
                assert applied_entries[0].command == {"chunk_id": "chunk-1", "content": "test"}
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_multiple_writes_applied_in_order(self, single_node_config):
        """Test that multiple writes are applied in order."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write multiple entries
                for i in range(5):
                    await coordinator.write(
                        command_type="test_command",
                        command={"index": i},
                    )

                # Wait for application
                await asyncio.sleep(0.1)

                # All should be applied in order
                assert len(applied_entries) == 5
                for i, entry in enumerate(applied_entries):
                    assert entry.command["index"] == i
                    assert entry.index == i + 1  # Log indices are 1-based
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_follower_rejects_writes(self, single_node_config):
        """Test that followers reject write attempts."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        try:
            # Node starts as follower
            assert await node.is_leader() is False

            # Write should fail
            with pytest.raises(NotLeaderError) as exc_info:
                await coordinator.write(
                    command_type="create_chunk",
                    command={"chunk_id": "chunk-1"},
                )

            # Error message should be helpful
            error_msg = str(exc_info.value).lower()
            assert "not the leader" in error_msg

        finally:
            await node.stop()

    async def test_write_waits_for_commit_before_returning(self, single_node_config):
        """Test that coordinator waits for commit before returning."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write an entry
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={"chunk_id": "chunk-1"},
                )

                # By the time write() returns, entry should be committed
                assert result["success"] is True
                assert node.volatile.commit_index >= result["index"]

                # Give state machine a moment to apply
                await asyncio.sleep(0.05)

                # Entry should be applied
                assert len(applied_entries) >= 1
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_concurrent_writes(self, single_node_config):
        """Test multiple concurrent writes."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Launch multiple concurrent writes
                async def write_entry(i):
                    return await coordinator.write(
                        command_type="test_command",
                        command={"id": i},
                    )

                results = await asyncio.gather(*[write_entry(i) for i in range(10)])

                # All should succeed
                assert all(r["success"] for r in results)

                # Indices should be sequential
                indices = [r["index"] for r in results]
                assert indices == list(range(1, 11))

                # Wait for application
                await asyncio.sleep(0.1)

                # All should be applied
                assert len(applied_entries) == 10
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_create_chunk_entry_includes_required_fields(self, single_node_config):
        """Test that create_chunk entries include all required fields.

        This test verifies that when a chunk is created through Raft, the log
        entry includes all the fields needed by the state machine (especially
        document_id, which is needed to update the document's chunk list).

        NOTE: Full end-to-end repository testing will be added when repositories are implemented.
        """
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        # Track applied entries
        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write a create_chunk entry through coordinator
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={
                        "chunk_id": "chunk-1",
                        "document_id": "doc-1",  # CRITICAL: document_id is required
                        "content": "Test chunk content",
                        "vector": [0.1, 0.2, 0.3],
                        "metadata": {},
                        "library_id": "lib-1",
                    },
                )

                assert result["success"] is True

                # Wait for state machine to apply entry
                await asyncio.sleep(0.1)

                # Verify entry was applied
                assert len(applied_entries) == 1
                entry = applied_entries[0]

                # CRITICAL CHECKS: Verify all required fields are present
                assert entry.command_type == "create_chunk"
                assert "chunk_id" in entry.command
                assert "document_id" in entry.command, (
                    "Missing document_id! State machine needs this to update "
                    "the document's chunk_ids list"
                )
                assert "content" in entry.command
                assert "vector" in entry.command

                # Verify the values
                assert entry.command["chunk_id"] == "chunk-1"
                assert entry.command["document_id"] == "doc-1"
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_state_machine_updates_document_chunk_list(self, single_node_config):
        """Test that state machine calls document_repo.add_chunk_id when chunk is created.

        This test catches Bug 2: forgetting to update the document's chunk list
        after creating a chunk. We use mocks to verify the method is called.

        IMPROVED: Uses asyncio.Event for deterministic synchronization instead of sleep.
        """
        from unittest.mock import AsyncMock, MagicMock
        from vectordb.clustering.raft_state_machine import RaftStateMachine

        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        # Event to signal when add_chunk_id is called
        chunk_id_added = asyncio.Event()

        # Create mock repositories
        mock_chunk_repo = MagicMock()
        mock_chunk_repo.create = AsyncMock()
        mock_chunk_repo.get_by_id = AsyncMock(return_value=None)  # Chunk doesn't exist yet

        mock_document_repo = MagicMock()

        # Mock that signals when called (better than arbitrary sleep)
        async def mock_add_chunk_id(*args, **kwargs):
            chunk_id_added.set()

        mock_document_repo.add_chunk_id = AsyncMock(side_effect=mock_add_chunk_id)

        mock_library_repo = MagicMock()
        mock_idempotency_repo = MagicMock()
        mock_idempotency_repo.get_by_id = AsyncMock(return_value=None)
        mock_idempotency_repo.store = AsyncMock()

        # Wire up state machine with mocked repos
        state_machine = RaftStateMachine(
            chunk_repo=mock_chunk_repo,
            document_repo=mock_document_repo,
            library_repo=mock_library_repo,
            idempotency_repo=mock_idempotency_repo,
            index_manager=None,
        )
        node.set_state_machine_callback(state_machine.apply_log_entry)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write a create_chunk entry
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={
                        "chunk_id": "chunk-1",
                        "document_id": "doc-1",
                        "content": "Test chunk content",
                        "vector": [0.1, 0.2, 0.3],
                        "metadata": {},
                    },
                )

                assert result["success"] is True

                # IMPROVED: Wait for actual event instead of arbitrary sleep
                # Fail fast if it doesn't happen within 1 second
                await asyncio.wait_for(chunk_id_added.wait(), timeout=1.0)

                # CRITICAL TEST: Verify chunk was created
                mock_chunk_repo.create.assert_called_once()

                # CRITICAL TEST: Verify document's chunk list was updated
                # This is Bug 2 - if we forget to call add_chunk_id, this test fails
                mock_document_repo.add_chunk_id.assert_called_once()

                # Verify it was called with the correct arguments
                call_args = mock_document_repo.add_chunk_id.call_args
                assert call_args is not None
                # First argument should be DocumentId("doc-1")
                assert str(call_args[0][0]) == "doc-1"
                # Second argument should be "chunk-1"
                assert call_args[0][1] == "chunk-1"

            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_chunk_creation_updates_document_behavior(self, single_node_config):
        """Test that chunk creation updates document chunk list (behavior-based, not mocks).

        IMPROVED: Tests actual behavior using in-memory repositories instead of mocking
        implementation details. This is more robust and tests what actually matters.
        """
        # Add test_utils to path for imports
        import sys
        from pathlib import Path

        test_utils_path = str(Path(__file__).parent.parent / "test_utils")
        if test_utils_path not in sys.path:
            sys.path.insert(0, test_utils_path)

        from raft_test_repos import (  # noqa: E402
            InMemoryChunkRepository,
            InMemoryDocumentRepository,
            InMemoryLibraryRepository,
        )
        from unittest.mock import AsyncMock, MagicMock  # noqa: E402
        from vectordb.clustering.raft_state_machine import RaftStateMachine  # noqa: E402
        from vectordb.domain.models.document import Document  # noqa: E402
        from datetime import UTC, datetime  # noqa: E402

        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        # Create in-memory repositories that track actual state
        chunk_repo = InMemoryChunkRepository()
        doc_repo = InMemoryDocumentRepository()
        library_repo = InMemoryLibraryRepository()

        # Create a test document with empty chunk list
        test_doc = Document(
            document_id="doc-1",
            library_id="lib-1",
            title="Test Doc",
            content="",
            metadata={},
            chunk_ids=[],  # Initially empty
            created_at=datetime.now(UTC),
        )
        await doc_repo.create(test_doc)

        # Create mock idempotency repo
        mock_idempotency_repo = MagicMock()
        mock_idempotency_repo.get_by_id = AsyncMock(return_value=None)
        mock_idempotency_repo.store = AsyncMock()

        # Wire up state machine with in-memory repos
        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=doc_repo,
            library_repo=library_repo,
            idempotency_repo=mock_idempotency_repo,
            index_manager=None,
        )
        node.set_state_machine_callback(state_machine.apply_log_entry)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write a create_chunk entry
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={
                        "chunk_id": "chunk-1",
                        "document_id": "doc-1",
                        "content": "Test chunk content",
                        "vector": [0.1, 0.2, 0.3],
                        "metadata": {},
                    },
                )

                assert result["success"] is True

                # IMPROVED: Use wait_for_commit instead of arbitrary sleep
                await node.wait_for_commit(result["index"], timeout=1.0)

                # TEST BEHAVIOR: Check the actual state, not method calls
                doc = await doc_repo.get_by_id("doc-1")
                assert doc is not None
                assert "chunk-1" in doc.chunk_ids, (
                    f"Bug 2 not caught! Document chunk list not updated. "
                    f"Expected ['chunk-1'], got {doc.chunk_ids}"
                )

                # Also verify chunk was created
                chunk = await chunk_repo.get_by_id("chunk-1")
                assert chunk is not None
                assert chunk.document_id == "doc-1"
                assert chunk.content == "Test chunk content"

            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_write_with_test_harness(self):
        """Test writes using the clean test harness (no manual state transitions).

        IMPROVED: Uses RaftTestCluster which handles:
        - Node lifecycle (start/stop)
        - Real leader election (not _become_leader())
        - Automatic replication
        - Clean context manager interface

        This is the LEAST BRITTLE approach - no manual state transitions!
        """
        # Add test_utils to path
        import sys
        from pathlib import Path

        test_utils_path = str(Path(__file__).parent.parent / "test_utils")
        if test_utils_path not in sys.path:
            sys.path.insert(0, test_utils_path)

        from raft_test_cluster import RaftTestCluster  # noqa: E402
        from raft_test_repos import (  # noqa: E402
            InMemoryChunkRepository,
            InMemoryDocumentRepository,
            InMemoryLibraryRepository,
        )
        from unittest.mock import AsyncMock, MagicMock  # noqa: E402
        from vectordb.clustering.raft_state_machine import RaftStateMachine  # noqa: E402
        from vectordb.domain.models.document import Document  # noqa: E402
        from datetime import UTC, datetime  # noqa: E402

        # Create in-memory repositories
        chunk_repo = InMemoryChunkRepository()
        doc_repo = InMemoryDocumentRepository()
        library_repo = InMemoryLibraryRepository()

        # Create test document
        test_doc = Document(
            document_id="doc-1",
            library_id="lib-1",
            title="Test Doc",
            content="",
            metadata={},
            chunk_ids=[],
            created_at=datetime.now(UTC),
        )
        await doc_repo.create(test_doc)

        # Use the clean test harness!
        async with RaftTestCluster(node_count=1) as cluster:
            # Create mock idempotency repo
            mock_idempotency_repo = MagicMock()
            mock_idempotency_repo.get_by_id = AsyncMock(return_value=None)
            mock_idempotency_repo.store = AsyncMock()

            # Wire up state machine
            state_machine = RaftStateMachine(
                chunk_repo=chunk_repo,
                document_repo=doc_repo,
                library_repo=library_repo,
                idempotency_repo=mock_idempotency_repo,
                index_manager=None,
            )
            cluster.leader.set_state_machine_callback(state_machine.apply_log_entry)

            # Write through the cluster (handles everything!)
            result = await cluster.write(
                command_type="create_chunk",
                command={
                    "chunk_id": "chunk-1",
                    "document_id": "doc-1",
                    "content": "Test chunk content",
                    "vector": [0.1, 0.2, 0.3],
                    "metadata": {},
                },
            )

            assert result["success"] is True

            # Verify behavior
            doc = await doc_repo.get_by_id("doc-1")
            assert doc is not None
            assert "chunk-1" in doc.chunk_ids

            chunk = await chunk_repo.get_by_id("chunk-1")
            assert chunk is not None
            assert chunk.content == "Test chunk content"

    async def test_multi_node_replication_with_harness(self):
        """Test real multi-node replication using the test harness.

        ULTIMATE TEST: Shows the cleanest possible approach:
        - No manual state transitions
        - Real leader election
        - Actual replication between nodes
        - Behavior-based assertions

        This is production-like testing!
        """
        # Add test_utils to path
        import sys
        from pathlib import Path

        test_utils_path = str(Path(__file__).parent.parent / "test_utils")
        if test_utils_path not in sys.path:
            sys.path.insert(0, test_utils_path)

        from raft_test_cluster import RaftTestCluster  # noqa: E402

        # 3-node cluster with real leader election!
        async with RaftTestCluster(node_count=3) as cluster:
            # Verify we have a leader
            leader = cluster.leader
            assert await leader.is_leader()

            # Write through the cluster
            result = await cluster.write(
                command_type="test_command",
                command={"data": "test"},
                timeout=2.0,
            )

            assert result["success"] is True

            # Wait a moment for replication to all nodes (heartbeat interval is 20ms)
            await asyncio.sleep(0.1)

            # Verify ALL nodes have the entry in their logs
            for node in cluster.nodes:
                assert len(node.persistent.log) == 1
                assert node.persistent.log[0].command_type == "test_command"
                assert node.persistent.log[0].command["data"] == "test"

            # Verify ALL nodes have committed the entry
            for node in cluster.nodes:
                assert node.volatile.commit_index >= 1, (
                    f"Node {node.node_id} hasn't committed entry "
                    f"(commit_index={node.volatile.commit_index})"
                )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
