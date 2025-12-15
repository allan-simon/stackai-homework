"""Integration tests for Raft heartbeat and leadership maintenance.

This test suite verifies Step 3 of the Raft implementation:
- Leaders send periodic heartbeats to followers
- Followers reset election timer on receiving heartbeat
- Leaders step down when discovering higher term
- Stable leadership is maintained in a 3-node cluster
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import NodeState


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


class TestHeartbeatMechanism:
    """Test heartbeat sending and receiving."""

    async def test_follower_receives_heartbeat_resets_timer(self, node_1_config):
        """Test that follower resets election timer when receiving heartbeat."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Node starts as follower
            assert await node.get_state() == NodeState.FOLLOWER
            initial_term = await node.get_term()

            # Simulate receiving heartbeat from leader
            term, success, match_index = await node.handle_append_entries(
                term=initial_term,
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[],  # Empty = heartbeat
                leader_commit=0,
            )

            # Should accept heartbeat
            assert success is True
            assert term == initial_term
            assert await node.get_leader_id() == "node-2"

            # Should still be follower
            assert await node.get_state() == NodeState.FOLLOWER

            # Wait less than election timeout - should NOT become candidate
            await asyncio.sleep(0.1)  # 100ms < 150ms min election timeout
            assert await node.get_state() == NodeState.FOLLOWER

        finally:
            await node.stop()

    async def test_follower_becomes_candidate_without_heartbeat(self, node_1_config):
        """Test that follower becomes candidate when election timer expires."""
        # Use shorter timeout for faster test
        config = RaftClusterConfig(
            node_id="node-1",
            nodes=node_1_config.nodes,
            election_timeout_min_ms=100,
            election_timeout_max_ms=150,
        )
        node = RaftNode(config)
        await node.start()

        try:
            # Node starts as follower
            assert await node.get_state() == NodeState.FOLLOWER

            # Wait for election timeout to expire
            await asyncio.sleep(0.2)  # 200ms > max election timeout

            # Should become candidate (no heartbeat received)
            assert await node.get_state() == NodeState.CANDIDATE

        finally:
            await node.stop()

    async def test_candidate_steps_down_on_heartbeat(self, node_1_config):
        """Test that candidate steps down to follower when receiving heartbeat from leader."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Force node to become candidate
            await node._become_candidate()
            assert await node.get_state() == NodeState.CANDIDATE
            candidate_term = await node.get_term()

            # Receive heartbeat from leader in same term
            term, success, match_index = await node.handle_append_entries(
                term=candidate_term,
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[],
                leader_commit=0,
            )

            # Should step down to follower
            assert await node.get_state() == NodeState.FOLLOWER
            assert await node.get_leader_id() == "node-2"
            assert success is True

        finally:
            await node.stop()

    async def test_node_rejects_stale_heartbeat(self, node_1_config):
        """Test that node rejects heartbeat with lower term."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Force node to term 5
            await node._become_follower(5)
            assert await node.get_term() == 5

            # Receive heartbeat from stale term
            term, success, match_index = await node.handle_append_entries(
                term=3,  # Stale term
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[],
                leader_commit=0,
            )

            # Should reject
            assert success is False
            assert term == 5  # Return current term
            assert await node.get_leader_id() is None  # Don't update leader

        finally:
            await node.stop()

    async def test_node_steps_down_on_higher_term_heartbeat(self, node_1_config):
        """Test that node steps down when receiving heartbeat with higher term."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Force node to be leader in term 3
            await node._become_follower(3)
            await node._become_candidate()
            await node._become_leader()
            assert await node.get_state() == NodeState.LEADER
            assert await node.get_term() == 4  # Candidate increments term

            # Receive heartbeat from higher term
            term, success, match_index = await node.handle_append_entries(
                term=10,  # Higher term
                leader_id="node-2",
                prev_log_index=0,
                prev_log_term=0,
                entries=[],
                leader_commit=0,
            )

            # Should step down to follower
            assert await node.get_state() == NodeState.FOLLOWER
            assert await node.get_term() == 10
            assert await node.get_leader_id() == "node-2"
            assert success is True

        finally:
            await node.stop()


class TestLeaderHeartbeatSending:
    """Test leader heartbeat sending mechanism."""

    async def test_leader_sends_heartbeats_periodically(self, node_1_config):
        """Test that leader sends periodic heartbeats to followers."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make this node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()
            assert await node.get_state() == NodeState.LEADER

            # Mock the RPC client to verify heartbeats are sent
            # Patch where used (raft_node), not where defined (raft_rpc)
            with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
                mock_rpc = AsyncMock()
                mock_rpc_class.return_value = mock_rpc

                # Mock successful heartbeat response
                from vectordb.clustering.raft_state import AppendEntriesResponse

                mock_rpc.send_append_entries.return_value = AppendEntriesResponse(
                    term=await node.get_term(), success=True, match_index=0
                )

                # Trigger heartbeat manually
                await node._send_heartbeats()

                # Verify heartbeats were sent to all peers
                assert mock_rpc.send_append_entries.call_count == 2  # 2 peers
                mock_rpc.close.assert_called_once()

        finally:
            await node.stop()

    async def test_leader_steps_down_on_higher_term_response(self, node_1_config):
        """Test that leader steps down when follower responds with higher term."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Make this node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()
            assert await node.get_state() == NodeState.LEADER
            leader_term = await node.get_term()

            # Mock RPC client to return higher term
            # Patch where used (raft_node), not where defined (raft_rpc)
            with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
                mock_rpc = AsyncMock()
                mock_rpc_class.return_value = mock_rpc

                from vectordb.clustering.raft_state import AppendEntriesResponse

                # Follower responds with higher term
                mock_rpc.send_append_entries.return_value = AppendEntriesResponse(
                    term=leader_term + 5, success=False, match_index=0
                )

                # Send heartbeats
                await node._send_heartbeats()

                # Should step down to follower
                assert await node.get_state() == NodeState.FOLLOWER
                assert await node.get_term() == leader_term + 5

        finally:
            await node.stop()

    async def test_heartbeat_timer_starts_when_becoming_leader(self, node_1_config):
        """Test that heartbeat timer is started when node becomes leader."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Node starts as follower - no heartbeat timer
            assert await node.get_state() == NodeState.FOLLOWER
            assert node._heartbeat_timer is None

            # Become leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Heartbeat timer should be active (asyncio.Task)
            assert node._heartbeat_timer is not None
            assert not node._heartbeat_timer.done()

        finally:
            await node.stop()

    async def test_heartbeat_timer_stopped_when_stepping_down(self, node_1_config):
        """Test that heartbeat timer is stopped when leader steps down."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            # Become leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()
            assert node._heartbeat_timer is not None

            # Step down to follower
            await node._become_follower(10)

            # Heartbeat timer should be stopped
            assert node._heartbeat_timer is None
            assert await node.get_state() == NodeState.FOLLOWER

        finally:
            await node.stop()


class TestLeadershipStability:
    """Test stable leadership maintenance in multi-node scenarios."""

    async def test_follower_does_not_election_with_heartbeats(self, node_1_config):
        """Test that follower doesn't start election while receiving heartbeats."""
        # Use custom timeout for testing
        config = RaftClusterConfig(
            node_id="node-1",
            nodes=node_1_config.nodes,
            election_timeout_min_ms=150,
            election_timeout_max_ms=200,
            heartbeat_interval_ms=50,
        )
        node = RaftNode(config)
        await node.start()

        try:
            assert await node.get_state() == NodeState.FOLLOWER

            # Send heartbeats every 50ms for 300ms total
            for _ in range(6):
                await node.handle_append_entries(
                    term=1,
                    leader_id="node-2",
                    prev_log_index=0,
                    prev_log_term=0,
                    entries=[],
                    leader_commit=0,
                )
                await asyncio.sleep(0.05)

            # Should still be follower (heartbeats prevent election)
            assert await node.get_state() == NodeState.FOLLOWER
            assert await node.get_leader_id() == "node-2"

        finally:
            await node.stop()

    async def test_multiple_heartbeats_maintain_leadership(self, node_1_config):
        """Test that continuous heartbeats maintain stable leadership."""
        node = RaftNode(node_1_config)
        await node.start()

        try:
            assert await node.get_state() == NodeState.FOLLOWER
            initial_term = await node.get_term()

            # Send 10 heartbeats
            for i in range(10):
                term, success, _ = await node.handle_append_entries(
                    term=initial_term,
                    leader_id="node-2",
                    prev_log_index=0,
                    prev_log_term=0,
                    entries=[],
                    leader_commit=0,
                )
                assert success is True
                await asyncio.sleep(0.02)

            # Should still be follower with same leader
            assert await node.get_state() == NodeState.FOLLOWER
            assert await node.get_leader_id() == "node-2"
            assert await node.get_term() == initial_term

        finally:
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
