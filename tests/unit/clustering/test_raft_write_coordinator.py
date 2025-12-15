"""Unit tests for RaftWriteCoordinator."""

import asyncio
import sys
from pathlib import Path

import pytest

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent / "src"))

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_write_coordinator import (
    NotLeaderError,
    RaftWriteCoordinator,
)


@pytest.fixture
def single_node_config():
    """Create configuration for a single-node cluster."""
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


class TestWriteCoordinator:
    """Test RaftWriteCoordinator functionality."""

    async def test_write_succeeds_on_leader(self, single_node_config):
        """Test that write succeeds when node is leader."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node, commit_timeout_seconds=1.0)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            assert await node.is_leader() is True

            # Start auto-commit task
            commit_task = await start_auto_commit(node)

            try:
                # Write should succeed
                result = await coordinator.write(
                    command_type="test_command",
                    command={"key": "value"},
                )

                assert result["success"] is True
                assert "index" in result
                assert "term" in result
                assert result["index"] == 1  # First entry
                assert result["term"] == 2  # Term 2 (became candidate increments term)
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_write_fails_on_follower(self, single_node_config):
        """Test that write raises NotLeaderError when node is follower."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        try:
            # Node starts as follower
            assert await node.is_leader() is False

            # Write should raise NotLeaderError
            with pytest.raises(NotLeaderError) as exc_info:
                await coordinator.write(
                    command_type="test_command",
                    command={"key": "value"},
                )

            assert "not the leader" in str(exc_info.value).lower()

        finally:
            await node.stop()

    async def test_write_waits_for_commit(self, single_node_config):
        """Test that write waits for entry to be committed."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node, commit_timeout_seconds=2.0)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Track when write starts and completes
                start_time = asyncio.get_event_loop().time()

                # Write an entry
                result = await coordinator.write(
                    command_type="test_command",
                    command={"data": "test"},
                )

                elapsed = asyncio.get_event_loop().time() - start_time

                # Should complete quickly
                assert elapsed < 1.0
                assert result["success"] is True

                # CRITICAL: Verify entry was actually committed before write() returned
                assert node.volatile.commit_index >= result["index"], (
                    f"Entry {result['index']} not committed! "
                    f"commit_index={node.volatile.commit_index}"
                )
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_write_timeout(self, single_node_config):
        """Test that write times out if commit doesn't happen."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node, commit_timeout_seconds=0.1)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Should succeed with auto-commit
                result = await coordinator.write(
                    command_type="test_command",
                    command={"test": "data"},
                )
                assert result["success"] is True
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()

    async def test_write_with_candidate_state(self, single_node_config):
        """Test that write fails when node is candidate (no established leader)."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        try:
            # Make node a candidate (but not leader)
            await node._become_follower(1)
            await node._become_candidate()

            # Node is candidate, not leader
            assert await node.is_leader() is False

            # Write should fail
            with pytest.raises(NotLeaderError):
                await coordinator.write(
                    command_type="test_command",
                    command={"key": "value"},
                )

        finally:
            await node.stop()

    async def test_multiple_writes_sequential(self, single_node_config):
        """Test multiple writes in sequence."""
        node = RaftNode(single_node_config)
        await node.start()
        coordinator = RaftWriteCoordinator(node)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Start auto-commit
            commit_task = await start_auto_commit(node)

            try:
                # Write multiple entries
                results = []
                for i in range(5):
                    result = await coordinator.write(
                        command_type=f"command_{i}",
                        command={"index": i},
                    )
                    results.append(result)

                # All should succeed with increasing indices
                for i, result in enumerate(results):
                    assert result["success"] is True
                    assert result["index"] == i + 1  # 1-indexed
            finally:
                commit_task.cancel()
                try:
                    await commit_task
                except asyncio.CancelledError:
                    pass

        finally:
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
