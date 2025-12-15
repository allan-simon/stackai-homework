"""Integration tests for Raft state machine application.

This test suite verifies Step 5 of the Raft implementation:
- Committed log entries are applied to the state machine
- last_applied advances correctly
- Entries are applied in order
- Both leaders and followers apply entries
- Callback mechanism works correctly
"""

import asyncio

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry, NodeState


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


class TestStateMachineApplication:
    """Test that committed entries are applied to state machine."""

    async def test_leader_applies_committed_entries(self, node_1_config):
        """Test that leader applies entries after they're committed."""
        node = RaftNode(node_1_config)
        await node.start()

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

            # Append some entries
            await node.append_entry(command={"key": "value1"}, command_type="test1")
            await node.append_entry(command={"key": "value2"}, command_type="test2")
            await node.append_entry(command={"key": "value3"}, command_type="test3")

            # Initially nothing should be applied (not committed yet)
            assert node.volatile.last_applied == 0
            assert len(applied_entries) == 0

            # Simulate majority replication by updating match_index
            node.leader.match_index["node-2"] = 3
            node.leader.match_index["node-3"] = 3

            # Trigger commit index update
            await node._update_commit_index()

            # Now entries should be committed and applied
            assert node.volatile.commit_index == 3
            assert node.volatile.last_applied == 3
            assert len(applied_entries) == 3

            # Verify entries were applied in order
            assert applied_entries[0].command == {"key": "value1"}
            assert applied_entries[0].command_type == "test1"
            assert applied_entries[1].command == {"key": "value2"}
            assert applied_entries[1].command_type == "test2"
            assert applied_entries[2].command == {"key": "value3"}
            assert applied_entries[2].command_type == "test3"

        finally:
            await node.stop()

    async def test_follower_applies_committed_entries_on_heartbeat(self, node_1_config):
        """Test that follower applies entries when leader advances commit_index."""
        node = RaftNode(node_1_config)
        await node.start()

        # Track applied entries
        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            # Node starts as follower
            assert await node.get_state() == NodeState.FOLLOWER

            # Leader sends entries
            term, success, match_index = await node.handle_append_entries(
                term=2,
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[
                    {
                        "term": 2,
                        "index": 1,
                        "command": {"action": "insert"},
                        "command_type": "insert_chunk",
                    },
                    {
                        "term": 2,
                        "index": 2,
                        "command": {"action": "update"},
                        "command_type": "update_doc",
                    },
                ],
                leader_commit=0,  # Leader hasn't committed yet
            )

            assert success is True
            assert len(node.persistent.log) == 2

            # Entries are in log but not applied yet
            assert node.volatile.commit_index == 0
            assert node.volatile.last_applied == 0
            assert len(applied_entries) == 0

            # Leader sends heartbeat with updated commit_index
            term, success, match_index = await node.handle_append_entries(
                term=2,
                leader_id="node-2",
                prev_log_index=2,
                prev_log_term=2,
                entries=[],  # Heartbeat
                leader_commit=2,  # Leader has committed both entries
            )

            assert success is True

            # Now entries should be applied
            assert node.volatile.commit_index == 2
            assert node.volatile.last_applied == 2
            assert len(applied_entries) == 2

            # Verify order
            assert applied_entries[0].command == {"action": "insert"}
            assert applied_entries[1].command == {"action": "update"}

        finally:
            await node.stop()

    async def test_follower_applies_entries_incrementally(self, node_1_config):
        """Test that follower applies entries incrementally as commit_index advances."""
        node = RaftNode(node_1_config)
        await node.start()

        applied_entries = []

        async def mock_callback(entry: LogEntry):
            applied_entries.append(entry)

        node.set_state_machine_callback(mock_callback)

        try:
            # Leader sends 5 entries
            await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[
                    {"term": 1, "index": i, "command": {"id": i}, "command_type": "test"}
                    for i in range(1, 6)
                ],
                leader_commit=0,
            )

            assert len(node.persistent.log) == 5
            assert node.volatile.last_applied == 0

            # Leader commits first 2 entries
            await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=5,
                prev_log_term=1,
                entries=[],
                leader_commit=2,
            )

            assert node.volatile.commit_index == 2
            assert node.volatile.last_applied == 2
            assert len(applied_entries) == 2

            # Leader commits next 2 entries
            await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=5,
                prev_log_term=1,
                entries=[],
                leader_commit=4,
            )

            assert node.volatile.commit_index == 4
            assert node.volatile.last_applied == 4
            assert len(applied_entries) == 4

            # Leader commits last entry
            await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=5,
                prev_log_term=1,
                entries=[],
                leader_commit=5,
            )

            assert node.volatile.commit_index == 5
            assert node.volatile.last_applied == 5
            assert len(applied_entries) == 5

        finally:
            await node.stop()

    async def test_no_callback_logs_but_doesnt_crash(self, node_1_config):
        """Test that nodes work without a callback (just log, don't apply)."""
        node = RaftNode(node_1_config)
        await node.start()

        # Don't set a callback

        try:
            # Make node leader and append entry
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            await node.append_entry(command={"test": "data"}, command_type="test")

            # Simulate majority replication
            node.leader.match_index["node-2"] = 1
            node.leader.match_index["node-3"] = 1
            await node._update_commit_index()

            # Entry should be committed and last_applied updated
            # (even without callback)
            assert node.volatile.commit_index == 1
            assert node.volatile.last_applied == 1

        finally:
            await node.stop()

    async def test_callback_exception_doesnt_block_progress(self, node_1_config):
        """Test that callback exceptions are caught and don't block progress."""
        node = RaftNode(node_1_config)
        await node.start()

        applied_count = [0]

        async def failing_callback(entry: LogEntry):
            applied_count[0] += 1
            if applied_count[0] == 2:
                raise Exception("Simulated failure")

        node.set_state_machine_callback(failing_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Append 3 entries
            await node.append_entry(command={"id": 1}, command_type="test")
            await node.append_entry(command={"id": 2}, command_type="test")
            await node.append_entry(command={"id": 3}, command_type="test")

            # Commit all
            node.leader.match_index["node-2"] = 3
            node.leader.match_index["node-3"] = 3
            await node._update_commit_index()

            # All should be applied despite exception on entry 2
            assert node.volatile.last_applied == 3
            assert applied_count[0] == 3

        finally:
            await node.stop()

    async def test_last_applied_never_exceeds_commit_index(self, node_1_config):
        """Test that last_applied never goes beyond commit_index."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Add entries but don't commit
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            await node.append_entry(command={"id": 1}, command_type="test")
            await node.append_entry(command={"id": 2}, command_type="test")
            await node.append_entry(command={"id": 3}, command_type="test")

            # No replication, so commit_index stays 0
            assert node.volatile.commit_index == 0
            assert node.volatile.last_applied == 0

            # Manually call apply (should do nothing)
            await node._apply_log_entries()
            assert node.volatile.last_applied == 0

            # Commit first entry
            node.leader.match_index["node-2"] = 1
            node.leader.match_index["node-3"] = 1
            await node._update_commit_index()

            assert node.volatile.commit_index == 1
            assert node.volatile.last_applied == 1

            # Calling again shouldn't advance last_applied
            await node._apply_log_entries()
            assert node.volatile.last_applied == 1

        finally:
            await node.stop()


class TestStateMachineOrdering:
    """Test that entries are applied in the correct order."""

    async def test_entries_applied_in_log_order(self, node_1_config):
        """Test that entries are always applied in log order."""
        node = RaftNode(node_1_config)
        await node.start()

        applied_order = []

        async def track_callback(entry: LogEntry):
            applied_order.append(entry.index)

        node.set_state_machine_callback(track_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Add 10 entries
            for i in range(1, 11):
                await node.append_entry(command={"seq": i}, command_type="test")

            # Commit all at once
            node.leader.match_index["node-2"] = 10
            node.leader.match_index["node-3"] = 10
            await node._update_commit_index()

            # Should be applied in order 1, 2, 3, ..., 10
            assert applied_order == list(range(1, 11))

        finally:
            await node.stop()

    async def test_concurrent_application(self, node_1_config):
        """Test that state machine application handles concurrent updates safely."""
        node = RaftNode(node_1_config)
        await node.start()

        applied_entries = []
        lock = asyncio.Lock()

        async def async_safe_callback(entry: LogEntry):
            # Callback is async and we track entries for verification
            applied_entries.append(entry.index)

        node.set_state_machine_callback(async_safe_callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Add entries
            for i in range(1, 21):
                await node.append_entry(command={"id": i}, command_type="test")

            # Commit in multiple concurrent tasks (simulate concurrent AppendEntries responses)
            async def commit_some():
                for _ in range(5):
                    # Update match indices
                    async with lock:
                        node.leader.match_index["node-2"] += 1
                        node.leader.match_index["node-3"] += 1
                    await node._update_commit_index()
                    await asyncio.sleep(0.001)

            # Run 4 tasks concurrently
            await asyncio.gather(*[commit_some() for _ in range(4)])

            # All entries should be applied exactly once in order
            assert len(applied_entries) == 20
            assert applied_entries == list(range(1, 21))

        finally:
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
