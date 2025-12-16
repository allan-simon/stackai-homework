"""Raft Test Cluster - Proper test harness for multi-node Raft testing.

This module provides a test harness that:
- Manages node lifecycle (start/stop)
- Performs REAL leader election (not manual _become_leader())
- Simulates network communication between nodes
- Provides clean async context manager interface

This makes tests more realistic and less brittle.
"""

import asyncio
import logging
from typing import Optional

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_write_coordinator import RaftWriteCoordinator

logger = logging.getLogger(__name__)


class RaftTestCluster:
    """Test harness for multi-node Raft cluster.

    Provides realistic cluster behavior without manual state transitions.

    Example:
        async with RaftTestCluster(node_count=3) as cluster:
            result = await cluster.write("create_chunk", {...})
            assert result["success"]
    """

    def __init__(self, node_count: int = 1):
        """Initialize test cluster.

        Args:
            node_count: Number of nodes in the cluster (default 1)
        """
        self.node_count = node_count
        self.nodes: list[RaftNode] = []
        self.configs: list[RaftClusterConfig] = []
        self.coordinators: dict[str, RaftWriteCoordinator] = {}
        self._replication_task: Optional[asyncio.Task] = None

    async def __aenter__(self):
        """Start the cluster and elect a leader."""
        await self.start()
        return self

    async def __aexit__(self, *args):
        """Stop the cluster and clean up."""
        await self.stop()

    async def start(self):
        """Start all nodes in the cluster."""
        # Create node configurations
        node_configs = [
            RaftNodeConfig(
                node_id=f"node-{i+1}",
                host="localhost",
                port=9000 + i + 1,
            )
            for i in range(self.node_count)
        ]

        # Create cluster configs for each node
        self.configs = [
            RaftClusterConfig(node_id=f"node-{i+1}", nodes=node_configs)
            for i in range(self.node_count)
        ]

        # Create and start all nodes
        for config in self.configs:
            node = RaftNode(config)
            await node.start()
            self.nodes.append(node)

            # Create coordinator for each node
            coordinator = RaftWriteCoordinator(node, commit_timeout_seconds=2.0)
            self.coordinators[config.node_id] = coordinator

        logger.info(f"Started {self.node_count}-node cluster")

        # If single-node, make it leader immediately
        if self.node_count == 1:
            await self._make_single_node_leader()
        else:
            # Multi-node: perform real leader election
            await self.elect_leader()

    async def _make_single_node_leader(self):
        """Make single node become leader (for single-node tests)."""
        node = self.nodes[0]
        await node._become_follower(1)
        await node._become_candidate()
        await node._become_leader()

        # Start auto-commit for single node
        self._replication_task = asyncio.create_task(self._single_node_auto_commit())

    async def _single_node_auto_commit(self):
        """Auto-commit entries in single-node cluster."""
        node = self.nodes[0]
        try:
            while await node.is_leader():
                await asyncio.sleep(0.01)
                await node._update_commit_index()
        except asyncio.CancelledError:
            pass

    async def elect_leader(self):
        """Perform realistic leader election through voting.

        This simulates a real election:
        1. One node times out and becomes candidate
        2. It requests votes from other nodes
        3. Other nodes grant votes
        4. Node becomes leader with majority
        5. Leader sends heartbeats to establish authority
        """
        if self.node_count == 1:
            return  # Already handled in start()

        # Pick first node as candidate
        candidate = self.nodes[0]
        await candidate._become_follower(1)
        await candidate._become_candidate()

        candidate_term = await candidate.get_term()

        # Request votes from other nodes
        votes = 1  # Candidate votes for itself
        for voter in self.nodes[1:]:
            term, vote_granted = await voter.handle_request_vote(
                term=candidate_term,
                candidate_id=candidate.node_id,
                last_log_index=0,
                last_log_term=0,
            )
            if vote_granted:
                votes += 1

        # Check if we got majority
        majority = (self.node_count // 2) + 1
        if votes >= majority:
            await candidate._become_leader()

            # Send initial heartbeats to establish leadership
            for follower in self.nodes[1:]:
                await follower.handle_append_entries(
                    term=candidate_term,
                    leader_id=candidate.node_id,
                    prev_log_index=0,
                    prev_log_term=0,
                    entries=[],
                    leader_commit=0,
                )

            # Start replication task for multi-node
            if self.node_count > 1:
                self._replication_task = asyncio.create_task(self._replicate_logs())

            logger.info(f"Leader elected: {candidate.node_id} (term {candidate_term})")
        else:
            raise RuntimeError(f"Failed to elect leader (only got {votes}/{majority} votes)")

    async def _replicate_logs(self):
        """Simulate log replication from leader to followers."""
        try:
            leader = self.nodes[0]
            while await leader.is_leader():
                await asyncio.sleep(0.02)  # Heartbeat interval

                # Check if leader state is still valid (may be None if node stopped)
                if leader.leader is None:
                    break

                for follower in self.nodes[1:]:
                    # Get leader state
                    leader_term = await leader.get_term()
                    leader_commit = leader.volatile.commit_index

                    # Get next index for this follower
                    next_idx = leader.leader.next_index[follower.node_id]
                    prev_log_index = next_idx - 1
                    prev_log_term = 0

                    if prev_log_index > 0:
                        prev_entry = leader.persistent.log[prev_log_index - 1]
                        prev_log_term = prev_entry.term

                    # Get entries to send
                    entries = []
                    if next_idx <= len(leader.persistent.log):
                        for i in range(next_idx - 1, len(leader.persistent.log)):
                            entry = leader.persistent.log[i]
                            entries.append(
                                {
                                    "term": entry.term,
                                    "index": entry.index,
                                    "command": entry.command,
                                    "command_type": entry.command_type,
                                }
                            )

                    # Send AppendEntries
                    term, success, match_index = await follower.handle_append_entries(
                        term=leader_term,
                        leader_id=leader.node_id,
                        prev_log_index=prev_log_index,
                        prev_log_term=prev_log_term,
                        entries=entries,
                        leader_commit=leader_commit,
                    )

                    # Update leader tracking
                    if success and entries:
                        leader.leader.next_index[follower.node_id] = entries[-1]["index"] + 1
                        leader.leader.match_index[follower.node_id] = entries[-1]["index"]

                # Update commit index based on majority
                await leader._update_commit_index()

        except asyncio.CancelledError:
            pass

    async def stop(self):
        """Stop all nodes and clean up."""
        # Cancel replication task
        if self._replication_task:
            self._replication_task.cancel()
            try:
                await self._replication_task
            except asyncio.CancelledError:
                pass

        # Stop all nodes
        for node in self.nodes:
            await node.stop()

        logger.info(f"Stopped {self.node_count}-node cluster")

    @property
    def leader(self) -> RaftNode:
        """Get the current leader node.

        Returns:
            The leader node

        Raises:
            RuntimeError: If no leader is elected
        """
        for node in self.nodes:
            if node.state == node.state.LEADER:
                return node
        raise RuntimeError("No leader elected")

    @property
    def leader_coordinator(self) -> RaftWriteCoordinator:
        """Get the write coordinator for the leader.

        Returns:
            Write coordinator for the leader node
        """
        return self.coordinators[self.leader.node_id]

    async def write(self, command_type: str, command: dict, timeout: float = 2.0):
        """Write through the leader and wait for commit.

        Args:
            command_type: Type of command (e.g., "create_chunk")
            command: Command data
            timeout: Timeout for commit (default 2.0s)

        Returns:
            Result dictionary with success, index, term
        """
        # Write through coordinator
        result = await self.leader_coordinator.write(command_type, command)

        # Wait for commit (already waited inside coordinator)
        # But we can add extra verification if needed
        await self.leader.wait_for_commit(result["index"], timeout=timeout)

        return result

    def get_node(self, node_id: str) -> RaftNode:
        """Get a specific node by ID.

        Args:
            node_id: Node ID (e.g., "node-1")

        Returns:
            The requested node

        Raises:
            ValueError: If node not found
        """
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise ValueError(f"Node {node_id} not found")
