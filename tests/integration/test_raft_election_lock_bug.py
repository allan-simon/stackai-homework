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
import time
from typing import List, Optional
from unittest.mock import AsyncMock, patch

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import NodeState, RequestVoteResponse


# =============================================================================
# Helper Functions for Event-Based Waiting
# =============================================================================


async def wait_for_leader(
    nodes: List[RaftNode], timeout: float = 5.0, poll_interval: float = 0.05
) -> Optional[RaftNode]:
    """Wait for a leader to be elected among the nodes.

    Args:
        nodes: List of RaftNode instances to check
        timeout: Maximum time to wait in seconds (default: 5.0)
        poll_interval: How often to check for leader in seconds (default: 0.05)

    Returns:
        The leader node if elected, None if timeout

    This is event-based (polls quickly) rather than time-based (fixed sleep),
    making tests both faster and more reliable.
    """
    start_time = time.time()

    while time.time() - start_time < timeout:
        # Check if any node is leader
        for node in nodes:
            if await node.get_state() == NodeState.LEADER:
                return node

        # Short poll interval - responds quickly to state changes
        await asyncio.sleep(poll_interval)

    return None


async def wait_for_condition(
    check_fn,
    timeout: float = 5.0,
    poll_interval: float = 0.05,
    error_msg: str = "Condition not met",
) -> bool:
    """Wait for a condition to become true.

    Args:
        check_fn: Async function that returns True when condition is met
        timeout: Maximum time to wait in seconds
        poll_interval: How often to check condition in seconds
        error_msg: Error message if timeout occurs

    Returns:
        True if condition met, raises TimeoutError otherwise
    """
    start_time = time.time()

    while time.time() - start_time < timeout:
        if await check_fn():
            return True
        await asyncio.sleep(poll_interval)

    raise TimeoutError(f"{error_msg} (waited {timeout}s)")


async def wait_for_rpc_calls(
    rpc_calls_list: list, min_calls: int = 1, timeout: float = 2.0, poll_interval: float = 0.05
) -> bool:
    """Wait for RPC calls to be made.

    Args:
        rpc_calls_list: List that gets populated with RPC calls
        min_calls: Minimum number of calls to wait for
        timeout: Maximum time to wait
        poll_interval: How often to check

    Returns:
        True if condition met, raises TimeoutError otherwise
    """

    async def check():
        return len(rpc_calls_list) >= min_calls

    await wait_for_condition(
        check, timeout=timeout, poll_interval=poll_interval, error_msg="RPC calls not made"
    )
    return True


# =============================================================================
# Test Fixtures
# =============================================================================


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


# =============================================================================
# Test Cases
# =============================================================================


class TestElectionLockReentrancy:
    """Test that elections complete without lock re-entrancy deadlock."""

    @pytest.mark.asyncio
    async def test_start_election_is_called_without_deadlock(self, three_node_configs):
        """Test that _start_election() is actually called (simpler test without mocking).

        This test verifies the core fix: that _start_election() is called after
        _on_election_timeout() releases the lock. With the bug, _start_election()
        would deadlock trying to re-acquire the lock and never be called.

        This test doesn't require complex mocking - it just verifies the method
        is called by checking for the log message that appears at the start of
        _start_election().
        """
        import logging

        # Create a simple 1-node cluster (no network needed)
        config = RaftClusterConfig(
            node_id="node-1",
            nodes=[RaftNodeConfig(node_id="node-1", host="localhost", port=9001)],
            election_timeout_min_ms=100,
            election_timeout_max_ms=150,
        )
        node = RaftNode(config)

        # Capture log messages
        logs_captured = []

        class LogCapture(logging.Handler):
            def emit(self, record):
                logs_captured.append(record.getMessage())

        handler = LogCapture()
        handler.setLevel(logging.DEBUG)
        logger = logging.getLogger("vectordb.clustering.raft_node")
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        try:
            await node.start()

            # Wait for _start_election() to be called
            async def check_start_election_called():
                return any("Starting election for term" in log for log in logs_captured)

            # With the bug: This would timeout because _start_election() never gets called
            # With the fix: We should see the log within ~200ms
            await wait_for_condition(
                check_start_election_called,
                timeout=2.0,
                error_msg="_start_election() was not called (likely deadlocked)",
            )

            # Verify we got the log
            assert any(
                "Starting election for term" in log for log in logs_captured
            ), f"_start_election() log not found. Logs captured: {logs_captured}"

        finally:
            logger.removeHandler(handler)
            logger.setLevel(original_level)
            await node.stop()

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
            # Parse port from URL (format: "http://localhost:9001")
            # Map port to node: 9001->node-1, 9002->node-2, 9003->node-3
            port_to_node = {
                "9001": nodes[0],  # node-1
                "9002": nodes[1],  # node-2
                "9003": nodes[2],  # node-3
            }

            # Extract port from URL
            for port, node in port_to_node.items():
                if port in node_url:
                    # Grant vote if we haven't voted yet
                    term, vote_granted = await node.handle_request_vote(
                        term=request.term,
                        candidate_id=request.candidate_id,
                        last_log_index=request.last_log_index,
                        last_log_term=request.last_log_term,
                    )
                    return RequestVoteResponse(term=term, vote_granted=vote_granted)
            return None

        # Mock heartbeat responses (leaders send AppendEntries RPCs)
        async def mock_send_append_entries(node_url: str, request):
            """Mock heartbeat RPC that acknowledges success."""
            from vectordb.clustering.raft_state import AppendEntriesResponse

            # Map port to node
            port_to_node = {
                "9001": nodes[0],
                "9002": nodes[1],
                "9003": nodes[2],
            }

            # Find target node by port and handle append entries
            for port, node in port_to_node.items():
                if port in node_url:
                    term, success, match_index = await node.handle_append_entries(
                        term=request.term,
                        leader_id=request.leader_id,
                        prev_log_index=request.prev_log_index,
                        prev_log_term=request.prev_log_term,
                        entries=request.entries,
                        leader_commit=request.leader_commit,
                    )
                    return AppendEntriesResponse(
                        term=term, success=success, match_index=match_index
                    )
            return None

        # Patch where used (raft_node), not where defined (raft_rpc)
        with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
            # Configure the mock RPC client
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote
            mock_rpc_instance.send_append_entries = mock_send_append_entries
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes - this starts their election timers
                for node in nodes:
                    await node.start()

                # Wait for leader election to complete (event-based, not time-based)
                # With the bug: This would timeout because elections deadlock
                # With the fix: A leader should be elected quickly (~300ms)
                leader = await wait_for_leader(nodes, timeout=5.0)

                # Assert: A leader should have been elected
                assert leader is not None, (
                    "No leader elected within timeout. "
                    "This likely indicates the lock re-entrancy bug is present."
                )

                # Wait for heartbeats to stabilize the cluster
                # (leader sends heartbeats, followers learn who the leader is)
                # Use event-based waiting instead of fixed sleep for CI reliability
                async def check_all_followers_know_leader():
                    for node in nodes:
                        state = await node.get_state()
                        leader_id = await node.get_leader_id()
                        print(f"[DEBUG] Node {node.node_id}: state={state}, leader_id={leader_id}")
                        if state != NodeState.LEADER:
                            if leader_id != leader.node_id:
                                print(
                                    f"[DEBUG] Node {node.node_id} doesn't know leader yet (expected {leader.node_id}, got {leader_id})"
                                )
                                return False
                    return True

                print(f"[DEBUG] Leader elected: {leader.node_id}")
                await wait_for_condition(
                    check_all_followers_know_leader,
                    timeout=1.0,
                    error_msg="Followers didn't learn about leader within timeout",
                )

                # Assert: Exactly one leader
                states = [await n.get_state() for n in nodes]
                leader_count = sum(1 for s in states if s == NodeState.LEADER)
                assert leader_count == 1, f"Expected exactly 1 leader, found {leader_count}"

                # Assert: Other nodes are followers
                follower_count = sum(1 for s in states if s == NodeState.FOLLOWER)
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

            # Map port to node: 9001->node-1, 9002->node-2, 9003->node-3
            port_to_node = {
                "9001": nodes[0],
                "9002": nodes[1],
                "9003": nodes[2],
            }

            # Find target node by port and grant vote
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

        # Patch where used (raft_node), not where defined (raft_rpc)
        with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes
                for node in nodes:
                    await node.start()

                # Wait for RPC calls to be made (event-based)
                await wait_for_rpc_calls(rpc_calls, min_calls=1, timeout=2.0)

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

        # Patch where used (raft_node), not where defined (raft_rpc)
        with patch("vectordb.clustering.raft_node.RaftRPCClient") as mock_rpc_class:
            mock_rpc_instance = AsyncMock()
            mock_rpc_instance.send_request_vote = mock_send_request_vote_deny
            mock_rpc_instance.close = AsyncMock()
            mock_rpc_class.return_value = mock_rpc_instance

            try:
                # Start all nodes
                for node in nodes:
                    await node.start()

                # Wait for terms to increment (indicating multiple elections)
                async def check_terms_incremented():
                    terms = [await node.get_term() for node in nodes]
                    return max(terms) >= 3

                # Wait for condition (event-based, not fixed sleep)
                await wait_for_condition(
                    check_terms_incremented,
                    timeout=2.0,
                    error_msg="Terms didn't increment (elections may be deadlocking)",
                )

                # Get final terms
                terms = [await node.get_term() for node in nodes]

                # Assert: Terms should have incremented significantly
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
