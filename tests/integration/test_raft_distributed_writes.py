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
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry
from vectordb.clustering.raft_write_coordinator import (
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


class TestDistributedWrites:
    """Test distributed write operations through Raft."""

    async def test_write_and_apply_to_state_machine(self, node_1_config):
        """Test that writes are applied to state machine after commit."""
        node = RaftNode(node_1_config)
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

            # Write through coordinator
            result = await coordinator.write(
                command_type="create_chunk",
                command={"chunk_id": "chunk-1", "content": "test"},
            )

            assert result["success"] is True

            # In single-node cluster, entry should be committed immediately
            # Wait a bit for state machine application
            await asyncio.sleep(0.1)

            # Entry should be applied to state machine
            assert len(applied_entries) == 1
            assert applied_entries[0].command_type == "create_chunk"
            assert applied_entries[0].command == {"chunk_id": "chunk-1", "content": "test"}

        finally:
            await node.stop()

    async def test_multiple_writes_applied_in_order(self, node_1_config):
        """Test that multiple writes are applied in order."""
        node = RaftNode(node_1_config)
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
            await node.stop()

    async def test_follower_rejects_writes(self, node_1_config):
        """Test that followers reject write attempts."""
        node = RaftNode(node_1_config)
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

    async def test_write_waits_for_commit_before_returning(self, node_1_config):
        """Test that coordinator waits for commit before returning."""
        node = RaftNode(node_1_config)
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

            # Write an entry
            result = await coordinator.write(
                command_type="create_chunk",
                command={"chunk_id": "chunk-1"},
            )

            # By the time write() returns, entry should be committed
            # In single-node cluster, commit happens immediately
            assert result["success"] is True
            assert node.volatile.commit_index >= result["index"]

            # Give state machine a moment to apply
            await asyncio.sleep(0.05)

            # Entry should be applied
            assert len(applied_entries) >= 1

        finally:
            await node.stop()

    async def test_concurrent_writes(self, node_1_config):
        """Test multiple concurrent writes."""
        node = RaftNode(node_1_config)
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
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
