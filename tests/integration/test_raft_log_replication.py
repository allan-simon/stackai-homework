"""Integration tests for Raft log replication.

This test suite verifies Step 4 of the Raft implementation:
- Leaders replicate log entries to followers
- Log consistency checks work correctly
- Conflict resolution works correctly
- Commit index is updated when majority replicates
- Entries are committed and applied correctly
"""

from unittest.mock import AsyncMock, patch

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry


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
def node_2_config(three_node_cluster_config):
    """Configuration for node 2."""
    return RaftClusterConfig(node_id="node-2", nodes=three_node_cluster_config)


@pytest.fixture
def node_3_config(three_node_cluster_config):
    """Configuration for node 3."""
    return RaftClusterConfig(node_id="node-3", nodes=three_node_cluster_config)


class TestLogConsistencyChecks:
    """Test log consistency checking during AppendEntries."""

    async def test_reject_if_log_too_short(self, node_1_config):
        """Test that follower rejects if prev_log_index > log length."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Node has empty log
            assert len(node.persistent.log) == 0

            # Leader tries to append at index 5 (but we have no entries)
            term, success, match_index = await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=5,  # We don't have this!
                prev_log_term=1,
                entries=[{"term": 1, "index": 6, "command": {}, "command_type": "test"}],
                leader_commit=0,
            )

            # Should reject
            assert success is False
            assert match_index == 0  # Our log length

        finally:
            await node.stop()

    async def test_reject_if_term_mismatch(self, node_1_config):
        """Test that follower rejects if prev_log_term doesn't match."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node some log entries
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
                LogEntry(term=1, index=2, command={}, command_type="test"),
                LogEntry(term=2, index=3, command={}, command_type="test"),
            ]

            # Leader tries to append at index 4, saying prev (index 3) has term 1
            # But actually index 3 has term 2
            term, success, match_index = await node.handle_append_entries(
                term=2,
                leader_id="node-2",
                prev_log_index=3,
                prev_log_term=1,  # Wrong! Should be 2
                entries=[{"term": 2, "index": 4, "command": {}, "command_type": "test"}],
                leader_commit=0,
            )

            # Should reject
            assert success is False
            assert match_index == 2  # Return prev_log_index - 1

        finally:
            await node.stop()

    async def test_accept_if_log_matches(self, node_1_config):
        """Test that follower accepts if log matches at prev_log_index."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node some log entries
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
                LogEntry(term=1, index=2, command={}, command_type="test"),
            ]

            # Leader appends new entry
            term, success, match_index = await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=2,
                prev_log_term=1,  # Matches!
                entries=[
                    {"term": 1, "index": 3, "command": {"key": "value"}, "command_type": "insert"}
                ],
                leader_commit=0,
            )

            # Should accept
            assert success is True
            assert len(node.persistent.log) == 3
            assert node.persistent.log[2].index == 3
            assert node.persistent.log[2].command == {"key": "value"}

        finally:
            await node.stop()


class TestConflictResolution:
    """Test log conflict resolution."""

    async def test_delete_conflicting_entries(self, node_1_config):
        """Test that conflicting entries are deleted."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node entries from an old term
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
                LogEntry(term=1, index=2, command={}, command_type="test"),
                LogEntry(
                    term=2, index=3, command={"old": "entry"}, command_type="old"
                ),  # Will conflict
                LogEntry(term=2, index=4, command={}, command_type="test"),  # Will be deleted
            ]

            # Leader sends new entry at index 3 with different term
            term, success, match_index = await node.handle_append_entries(
                term=3,
                leader_id="node-2",
                prev_log_index=2,
                prev_log_term=1,
                entries=[
                    {"term": 3, "index": 3, "command": {"new": "entry"}, "command_type": "new"}
                ],
                leader_commit=0,
            )

            # Should accept and delete conflicting entries
            assert success is True
            assert len(node.persistent.log) == 3  # Entries 1, 2, 3 (new)
            assert node.persistent.log[2].term == 3
            assert node.persistent.log[2].command == {"new": "entry"}

        finally:
            await node.stop()

    async def test_append_multiple_entries(self, node_1_config):
        """Test appending multiple new entries."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node initial entries
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
            ]

            # Leader sends multiple new entries
            term, success, match_index = await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=1,
                prev_log_term=1,
                entries=[
                    {"term": 1, "index": 2, "command": {"a": 1}, "command_type": "cmd_a"},
                    {"term": 1, "index": 3, "command": {"b": 2}, "command_type": "cmd_b"},
                    {"term": 1, "index": 4, "command": {"c": 3}, "command_type": "cmd_c"},
                ],
                leader_commit=0,
            )

            # Should accept all
            assert success is True
            assert len(node.persistent.log) == 4
            assert node.persistent.log[1].command == {"a": 1}
            assert node.persistent.log[2].command == {"b": 2}
            assert node.persistent.log[3].command == {"c": 3}

        finally:
            await node.stop()


class TestCommitIndexUpdates:
    """Test commit index updates."""

    async def test_follower_updates_commit_index(self, node_1_config):
        """Test that follower updates commit_index from leader_commit."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node some entries
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
                LogEntry(term=1, index=2, command={}, command_type="test"),
                LogEntry(term=1, index=3, command={}, command_type="test"),
            ]
            assert node.volatile.commit_index == 0

            # Leader says commit_index is 2
            term, success, match_index = await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=3,
                prev_log_term=1,
                entries=[],  # Heartbeat
                leader_commit=2,  # Leader has committed up to index 2
            )

            # Should update commit_index
            assert success is True
            assert node.volatile.commit_index == 2

        finally:
            await node.stop()

    async def test_commit_index_limited_by_log_length(self, node_1_config):
        """Test that commit_index doesn't exceed log length."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Give node some entries
            node.persistent.log = [
                LogEntry(term=1, index=1, command={}, command_type="test"),
                LogEntry(term=1, index=2, command={}, command_type="test"),
            ]

            # Leader says commit_index is 5, but we only have 2 entries
            term, success, match_index = await node.handle_append_entries(
                term=1,
                leader_id="node-2",
                prev_log_index=2,
                prev_log_term=1,
                entries=[],
                leader_commit=5,  # Too high!
            )

            # Should cap at log length
            assert success is True
            assert node.volatile.commit_index == 2  # Not 5

        finally:
            await node.stop()


class TestLeaderLogReplication:
    """Test leader log replication logic."""

    async def test_leader_appends_entry_to_log(self, node_1_config):
        """Test that leader can append entries to its own log."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()
            assert await node.is_leader()

            # Append an entry
            index = await node.append_entry(
                command={"operation": "insert", "data": "test"},
                command_type="insert_chunk",
            )

            # Should append to log
            assert index == 1
            assert len(node.persistent.log) == 1
            assert node.persistent.log[0].index == 1
            assert node.persistent.log[0].term == await node.get_term()
            assert node.persistent.log[0].command_type == "insert_chunk"

        finally:
            await node.stop()

    async def test_non_leader_cannot_append(self, node_1_config):
        """Test that non-leader cannot append entries."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Node is follower
            assert not await node.is_leader()

            # Try to append - should raise
            with pytest.raises(RuntimeError, match="not the leader"):
                await node.append_entry(command={}, command_type="test")

        finally:
            await node.stop()

    async def test_leader_replicates_to_followers(self, node_1_config):
        """Test that leader sends entries to followers."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Append some entries
            await node.append_entry(command={"a": 1}, command_type="cmd_a")
            await node.append_entry(command={"b": 2}, command_type="cmd_b")
            assert len(node.persistent.log) == 2

            # Mock RPC to verify entries are sent
            # Patch where used (raft_node), not where defined (raft_rpc)
            with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
                mock_rpc = AsyncMock()
                mock_rpc_class.return_value = mock_rpc

                from vectordb.clustering.raft_state import AppendEntriesResponse

                # Mock successful response
                mock_rpc.send_append_entries.return_value = AppendEntriesResponse(
                    term=await node.get_term(), success=True, match_index=2
                )

                # Trigger replication
                await node._send_heartbeats()

                # Verify entries were sent
                assert mock_rpc.send_append_entries.call_count == 2  # 2 peers
                call_args = mock_rpc.send_append_entries.call_args_list[0][0]
                request = call_args[1]
                assert len(request.entries) == 2  # Both entries sent

        finally:
            await node.stop()

    async def test_leader_updates_next_index_on_success(self, node_1_config):
        """Test that leader updates next_index when follower succeeds."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Initial next_index should be 1 (no entries yet)
            peer_id = "node-2"
            assert node.leader.next_index[peer_id] == 1

            # Append entries
            await node.append_entry(command={"a": 1}, command_type="test")
            await node.append_entry(command={"b": 2}, command_type="test")

            # Mock successful replication
            # Patch where used (raft_node), not where defined (raft_rpc)
            with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
                mock_rpc = AsyncMock()
                mock_rpc_class.return_value = mock_rpc

                from vectordb.clustering.raft_state import AppendEntriesResponse

                mock_rpc.send_append_entries.return_value = AppendEntriesResponse(
                    term=await node.get_term(), success=True, match_index=2
                )

                await node._send_heartbeats()

                # next_index should advance
                assert node.leader.next_index[peer_id] == 3  # match_index + 1
                assert node.leader.match_index[peer_id] == 2

        finally:
            await node.stop()

    async def test_leader_decrements_next_index_on_failure(self, node_1_config):
        """Test that leader decrements next_index when follower rejects."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Manually set next_index to 5
            peer_id = "node-2"
            node.leader.next_index[peer_id] = 5

            # Mock rejection - patch where used, not where defined (due to module-level import)
            with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
                mock_rpc = AsyncMock()
                mock_rpc_class.return_value = mock_rpc

                from vectordb.clustering.raft_state import AppendEntriesResponse

                mock_rpc.send_append_entries.return_value = AppendEntriesResponse(
                    term=await node.get_term(), success=False, match_index=3
                )

                await node._send_heartbeats()

                # next_index should decrement to match_index + 1
                assert node.leader.next_index[peer_id] == 4  # match_index + 1

        finally:
            await node.stop()


class TestCommitIndexAdvancement:
    """Test commit index advancement based on majority replication."""

    async def test_commit_index_advances_when_majority_replicates(self, node_1_config):
        """Test that commit_index advances when majority has replicated."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader in term 5
            await node._become_follower(4)
            await node._become_candidate()
            await node._become_leader()

            # Append entries from current term
            await node.append_entry(command={"a": 1}, command_type="test")
            await node.append_entry(command={"b": 2}, command_type="test")
            await node.append_entry(command={"c": 3}, command_type="test")

            # Initially not committed
            assert node.volatile.commit_index == 0

            # Simulate: node-2 has replicated up to index 2
            node.leader.match_index["node-2"] = 2
            # Simulate: node-3 has replicated up to index 1
            node.leader.match_index["node-3"] = 1

            # Call update commit index
            await node._update_commit_index()

            # Majority (2 out of 3) have index 2, so commit_index should be 2
            # (leader has 3, node-2 has 2, node-3 has 1 → majority at 2)
            assert node.volatile.commit_index == 2

        finally:
            await node.stop()

    async def test_commit_index_only_from_current_term(self, node_1_config):
        """Test that leader only commits entries from current term."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make node the leader in term 5
            await node._become_follower(4)
            await node._become_candidate()
            await node._become_leader()

            # Add entries from previous term
            node.persistent.log = [
                LogEntry(term=3, index=1, command={}, command_type="old"),
                LogEntry(term=3, index=2, command={}, command_type="old"),
            ]

            # Simulate majority replication
            node.leader.match_index["node-2"] = 2
            node.leader.match_index["node-3"] = 2

            # Call update
            await node._update_commit_index()

            # Should NOT commit (entries from old term)
            assert node.volatile.commit_index == 0

            # Now add entry from current term
            await node.append_entry(command={}, command_type="new")

            # Update match indices
            node.leader.match_index["node-2"] = 3
            node.leader.match_index["node-3"] = 3

            # Call update
            await node._update_commit_index()

            # NOW should commit (including old entries)
            assert node.volatile.commit_index == 3

        finally:
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
