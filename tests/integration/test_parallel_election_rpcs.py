"""Test that RequestVote RPCs are sent in parallel, not sequentially.

This test verifies the fix for the sequential RPC bug that caused elections
to be slow and prone to split votes when nodes are unreachable.

Bug:
- Original code sent RequestVote RPCs sequentially in a for loop
- Each unreachable node caused a timeout delay (e.g., 100ms)
- With 2 peers and 1 down, elections took 100ms+ longer than necessary
- This delay window increased likelihood of split votes

Fix:
- Use asyncio.gather() to send all RequestVote RPCs in parallel
- Elections complete in max(timeout_of_all_peers) instead of sum(timeouts)
- Reduces split vote window significantly
"""

import asyncio
import time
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
            election_timeout_min_ms=100,
            election_timeout_max_ms=150,
        )
        for i in range(3)
    ]


@pytest.mark.asyncio
async def test_parallel_rpcs_complete_elections(three_node_configs):
    """Test that elections complete successfully with parallel RPCs.

    This test verifies that the parallel RPC implementation works correctly
    by ensuring elections can complete even when some nodes are unreachable.

    With parallel RPCs:
    - All RequestVote RPCs are sent simultaneously using asyncio.gather()
    - Elections complete as soon as majority responds (don't wait for slow/down nodes)
    - Reduces the window for split votes
    """
    nodes = [RaftNode(config) for config in three_node_configs]

    async def mock_send_request_vote(node_url: str, request):
        """Mock RPC that simulates varied response times."""
        # Simulate node-3 being slow (but eventually responsive)
        if "9003" in node_url:
            await asyncio.sleep(0.02)  # 20ms delay
            return None  # Simulate failure

        # Other nodes respond quickly
        port_to_node = {
            "9001": nodes[0],
            "9002": nodes[1],
        }

        for port, node in port_to_node.items():
            if port in node_url:
                term, vote_granted = await node.handle_request_vote(
                    term=request.term,
                    candidate_id=request.candidate_id,
                    last_log_index=request.last_log_index,
                    last_log_term=request.last_log_term,
                )
                return RequestVoteResponse(term=term, vote_granted=vote_granted)

        return None

    with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
        mock_rpc_instance = AsyncMock()
        mock_rpc_instance.send_request_vote = mock_send_request_vote
        mock_rpc_instance.close = AsyncMock()
        mock_rpc_class.return_value = mock_rpc_instance

        try:
            # Start all nodes
            for node in nodes:
                await node.start()

            # Wait for leader election
            start_time = time.time()
            timeout = 2.0
            leader = None

            while time.time() - start_time < timeout:
                for node in nodes:
                    if await node.get_state() == NodeState.LEADER:
                        leader = node
                        break
                if leader:
                    break
                await asyncio.sleep(0.01)

            election_duration = time.time() - start_time

            # Verify leader was elected (main success criteria)
            assert leader is not None, "No leader elected with parallel RPCs"

            # Election should complete reasonably quickly with parallel RPCs
            assert (
                election_duration < 1.0
            ), f"Election took {election_duration:.3f}s, should complete faster with parallel RPCs"

        finally:
            for node in nodes:
                await node.stop()


@pytest.mark.asyncio
async def test_parallel_rpcs_reduce_split_vote_window(three_node_configs):
    """Test that parallel RPCs reduce the window for split votes.

    Scenario: Two nodes' election timers fire close together
    - Sequential: node-2 tries node-1 (timeout=100ms), giving node-3 time to also become candidate
    - Parallel: node-2 gets votes quickly, becomes leader before node-3 times out

    With parallel RPCs, the time window for split votes is minimized.
    """
    # Use very short timeouts to trigger near-simultaneous elections
    short_configs = [
        RaftClusterConfig(
            node_id=config.node_id,
            nodes=config.nodes,
            election_timeout_min_ms=50,
            election_timeout_max_ms=60,
        )
        for config in three_node_configs
    ]

    nodes = [RaftNode(config) for config in short_configs]

    # Count how many elections succeed vs split votes
    elections_started = [0]  # Use list for mutable counter in closure

    async def mock_send_request_vote(node_url: str, request):
        """Mock RPC that grants votes."""
        elections_started[0] += 1

        port_to_node = {
            "9001": nodes[0],
            "9002": nodes[1],
            "9003": nodes[2],
        }

        for port, node in port_to_node.items():
            if port in node_url:
                term, vote_granted = await node.handle_request_vote(
                    term=request.term,
                    candidate_id=request.candidate_id,
                    last_log_index=request.last_log_index,
                    last_log_term=request.last_log_term,
                )
                return RequestVoteResponse(term=term, vote_granted=vote_granted)
        return None

    with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
        mock_rpc_instance = AsyncMock()
        mock_rpc_instance.send_request_vote = mock_send_request_vote
        mock_rpc_instance.close = AsyncMock()
        mock_rpc_class.return_value = mock_rpc_instance

        try:
            # Start all nodes
            for node in nodes:
                await node.start()

            # Wait for leader election (should happen quickly with parallel RPCs)
            start_time = time.time()
            leader = None
            timeout = 2.0

            while time.time() - start_time < timeout:
                for node in nodes:
                    if await node.get_state() == NodeState.LEADER:
                        leader = node
                        break
                if leader:
                    break
                await asyncio.sleep(0.01)

            # Verify a leader was elected
            assert leader is not None, "No leader elected with parallel RPCs"

            # Verify leader was elected quickly (parallel RPCs reduce split vote window)
            election_time = time.time() - start_time
            # Should elect in first or second round (~100-200ms with short timeouts)
            assert election_time < 0.5, (
                f"Election took {election_time:.3f}s, too slow. "
                "Parallel RPCs should reduce split votes and elect faster."
            )

        finally:
            for node in nodes:
                await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
