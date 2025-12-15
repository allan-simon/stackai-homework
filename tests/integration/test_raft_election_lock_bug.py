"""Regression test for Raft election lock re-entrancy bug.

This test catches the bug where _on_election_timeout() held a lock while calling
_start_election(), which tried to acquire the same lock again, causing a deadlock
and preventing elections from completing.

Bug Symptoms:
- Terms increment rapidly but no leader is elected
- "Election timeout in candidate state" logs but no "Starting election" logs
- Nodes stuck in CANDIDATE state indefinitely
- SDK reports "No leader found in Raft cluster"

Fix:
- Release the lock in _on_election_timeout() before calling _start_election()
- Allows elections to proceed without lock re-entrancy
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import NodeState, RequestVoteResponse


@pytest.fixture
def three_node_configs():
    """Create configurations for a 3-node cluster."""
    nodes = [
        RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
        RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
        RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
    ]
    return [
        RaftClusterConfig(
            node_id=f"node-{i+1}",
            nodes=nodes,
            election_timeout_min_ms=100,  # Shorter for faster test
            election_timeout_max_ms=150,
        )
        for i in range(3)
    ]


class TestElectionLockReentrancy:
    """Test that elections complete without lock re-entrancy deadlock."""

    @pytest.mark.asyncio
    async def test_election_completes_without_deadlock(self, three_node_configs):
        """Test that a leader is elected when election timer fires naturally.

        This test would fail with the lock re-entrancy bug because:
        1. Election timer fires → calls _on_election_timeout()
        2. _on_election_timeout() holds lock and calls _start_election()
        3. _start_election() tries to acquire same lock → DEADLOCK
        4. Elections never send RPCs, no leader elected
        5. Test times out waiting for a leader

        With the fix, the lock is released before _start_election(), allowing
        elections to proceed normally.
        """
        nodes = [RaftNode(config) for config in three_node_configs]

        # Mock the RPC client to simulate successful voting
        async def mock_send_request_vote(node_url: str, request):
            """Mock RPC that grants votes to the first candidate."""
            # Parse node ID from URL
            for node in nodes:
                if node.node_id in node_url:
                    # Grant vote if we haven't voted yet
                    term, vote_granted = await node.handle_request_vote(
                        term=request.term,
                        candidate_id=request.candidate_id,
                        last_log_index=request.last_log_index,
                        last_log_term=request.last_log_term,
                    )
                    return RequestVoteResponse(term=term, vote_granted=vote_granted)
            return None

        with patch("vectordb.clustering.raft_rpc.RaftRPCClient") as mock_rpc_class:
            # Configure the mock RPC client
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes - this starts their election timers
                for node in nodes:
                    await node.start()

                # Wait for leader election to complete
                # With the bug: This would timeout because elections deadlock
                # With the fix: A leader should be elected within ~300ms (2x max election timeout)
                leader = None
                for _ in range(20):  # Wait up to 2 seconds (20 * 100ms)
                    await asyncio.sleep(0.1)

                    # Check if any node became leader
                    for node in nodes:
                        if await node.get_state() == NodeState.LEADER:
                            leader = node
                            break

                    if leader:
                        break

                # Assert: A leader should have been elected
                assert leader is not None, (
                    "No leader elected within timeout. "
                    "This likely indicates the lock re-entrancy bug is present."
                )

                # Assert: Exactly one leader
                leader_count = sum(1 for n in nodes if await n.get_state() == NodeState.LEADER)
                assert leader_count == 1, f"Expected exactly 1 leader, found {leader_count}"

                # Assert: Other nodes are followers
                follower_count = sum(1 for n in nodes if await n.get_state() == NodeState.FOLLOWER)
                assert follower_count == 2, f"Expected 2 followers, found {follower_count}"

                # Assert: All nodes know about the leader
                for node in nodes:
                    leader_id = await node.get_leader_id()
                    if await node.get_state() != NodeState.LEADER:
                        assert leader_id == leader.node_id, (
                            f"Node {node.node_id} doesn't know the leader. "
                            f"Expected {leader.node_id}, got {leader_id}"
                        )

            finally:
                # Clean up
                for node in nodes:
                    await node.stop()

    @pytest.mark.asyncio
    async def test_election_sends_rpc_calls(self, three_node_configs):
        """Test that elections actually send RequestVote RPCs.

        With the lock bug, _start_election() would deadlock before reaching
        the RPC sending code. This test verifies that RPCs are actually sent.
        """
        nodes = [RaftNode(config) for config in three_node_configs]

        # Track RPC calls
        rpc_calls = []

        async def mock_send_request_vote(node_url: str, request):
            """Mock RPC that tracks calls and grants votes."""
            rpc_calls.append({"url": node_url, "request": request})

            # Find target node and grant vote
            for node in nodes:
                if node.node_id in node_url:
                    term, vote_granted = await node.handle_request_vote(
                        term=request.term,
                        candidate_id=request.candidate_id,
                        last_log_index=request.last_log_index,
                        last_log_term=request.last_log_term,
                    )
                    return RequestVoteResponse(term=term, vote_granted=vote_granted)
            return None

        with patch("vectordb.clustering.raft_rpc.RaftRPCClient") as mock_rpc_class:
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes
                for node in nodes:
                    await node.start()

                # Wait for election activity
                await asyncio.sleep(0.5)  # Wait for at least one election cycle

                # Assert: RequestVote RPCs should have been sent
                assert len(rpc_calls) > 0, (
                    "No RequestVote RPCs were sent. "
                    "This indicates elections are deadlocking before sending RPCs."
                )

                # Assert: RPCs should be for votes (not empty)
                for call in rpc_calls:
                    assert call["request"].candidate_id is not None
                    assert call["request"].term > 0

            finally:
                for node in nodes:
                    await node.stop()

    @pytest.mark.asyncio
    async def test_multiple_election_cycles_without_deadlock(self, three_node_configs):
        """Test that multiple election cycles can occur without deadlocking.

        With the bug, each election attempt would create a new deadlocked task,
        piling up blocked tasks. This test verifies that elections can happen
        repeatedly without issues.
        """
        # Use even shorter timeouts to trigger multiple elections
        short_timeout_configs = [
            RaftClusterConfig(
                node_id=config.node_id,
                nodes=config.nodes,
                election_timeout_min_ms=50,  # Very short
                election_timeout_max_ms=80,
            )
            for config in three_node_configs
        ]

        nodes = [RaftNode(config) for config in short_timeout_configs]

        # Mock RPC to NOT grant votes, forcing multiple election cycles
        async def mock_send_request_vote_deny(node_url: str, request):
            """Mock RPC that denies votes to force multiple elections."""
            return RequestVoteResponse(term=request.term, vote_granted=False)

        with patch("vectordb.clustering.raft_rpc.RaftRPCClient") as mock_rpc_class:
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote_deny
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes
                for node in nodes:
                    await node.start()

                # Wait for multiple election cycles
                await asyncio.sleep(0.5)  # Should have ~5-10 election attempts

                # Get terms from all nodes
                terms = [await node.get_term() for node in nodes]

                # Assert: Terms should have incremented significantly
                # Each failed election increments term, so we should see terms > 1
                # With the bug, elections would deadlock and terms wouldn't increment properly
                assert max(terms) >= 3, (
                    f"Terms didn't increment enough: {terms}. "
                    "This suggests elections are deadlocking."
                )

                # Assert: All nodes should still be responsive (not completely deadlocked)
                for node in nodes:
                    state = await node.get_state()
                    # Nodes should be in CANDIDATE or FOLLOWER state (not completely stuck)
                    assert state in (NodeState.CANDIDATE, NodeState.FOLLOWER)

            finally:
                for node in nodes:
                    await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
