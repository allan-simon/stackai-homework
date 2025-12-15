"""Raft Write Coordinator - Routes write operations through Raft consensus.

This module provides the bridge between the API layer and Raft consensus.
It converts write operations into Raft log entries, replicates them through
consensus, and waits for them to be committed.
"""

import logging
from typing import Any

from vectordb.clustering.raft_node import RaftNode

logger = logging.getLogger(__name__)


class RaftWriteCoordinator:
    """Coordinates write operations through Raft consensus.

    This class provides a high-level interface for routing write operations
    through Raft. It handles:
    - Converting operations to log entries
    - Appending to Raft log (triggers replication)
    - Waiting for commit confirmation
    - Leader forwarding (followers redirect to leader)
    """

    def __init__(self, raft_node: RaftNode, commit_timeout_seconds: float = 5.0):
        """Initialize the write coordinator.

        Args:
            raft_node: The Raft node to coordinate writes through
            commit_timeout_seconds: Max time to wait for commit (default 5s)
        """
        self.raft_node = raft_node
        self.commit_timeout = commit_timeout_seconds

    async def write(
        self,
        command_type: str,
        command: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a write operation through Raft consensus.

        This method:
        1. Checks if this node is the leader (followers can't accept writes)
        2. Appends the operation to the Raft log
        3. Waits for the entry to be committed (replicated to majority)
        4. Returns success or raises an error

        Args:
            command_type: Type of operation (e.g., "create_chunk", "update_document")
            command: The operation data (e.g., {"chunk_id": "...", "content": "..."})

        Returns:
            Dictionary with result:
            {
                "success": True,
                "index": 42,  # Log index where entry was committed
                "term": 3,    # Term when entry was committed
            }

        Raises:
            NotLeaderError: If this node is not the leader
            TimeoutError: If commit doesn't happen within timeout
            Exception: For other errors during replication
        """
        # Check if this node is the leader
        if not await self.raft_node.is_leader():
            leader_id = await self.raft_node.get_leader_id()
            raise NotLeaderError(
                f"This node is not the leader. "
                f"Current leader: {leader_id or 'unknown (no leader elected yet)'}"
            )

        # Get current commit index before appending
        initial_commit_index = self.raft_node.volatile.commit_index

        # Append entry to Raft log (this triggers replication)
        logger.info(f"Appending entry to Raft log: {command_type}")
        log_index = await self.raft_node.append_entry(
            command=command,
            command_type=command_type,
        )

        logger.debug(
            f"Entry appended at index {log_index}, waiting for commit "
            f"(current commit_index={initial_commit_index})"
        )

        # Wait for this entry to be committed
        try:
            await self.raft_node.wait_for_commit(log_index, timeout=self.commit_timeout)
        except TimeoutError:
            logger.error(
                f"Timeout waiting for log entry {log_index} to be committed "
                f"(waited {self.commit_timeout}s)"
            )
            raise

        current_term = await self.raft_node.get_term()
        logger.info(f"Log entry {log_index} committed successfully " f"(term={current_term})")

        return {
            "success": True,
            "index": log_index,
            "term": current_term,
        }


class NotLeaderError(Exception):
    """Raised when a write is attempted on a non-leader node."""

    pass
