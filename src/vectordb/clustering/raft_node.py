"""Raft consensus algorithm - Node implementation.

This module implements the core Raft node state machine that handles:
- State transitions (Follower → Candidate → Leader)
- Term management and voting
- Timer management (election timeout, heartbeat)

This is Step 1 of the Raft implementation: Foundation & State Machine.
Next steps will add RPC handling, log replication, and SQLite integration.
"""

import logging
import random
import threading
import time
from typing import Optional

from vectordb.clustering.raft_config import RaftClusterConfig
from vectordb.clustering.raft_state import (
    NodeState,
    RaftLeaderState,
    RaftPersistentState,
    RaftVolatileState,
)

logger = logging.getLogger(__name__)


class RaftNode:
    """Raft consensus node implementing the Raft state machine.

    This class manages the core Raft protocol state machine:
    - Maintains persistent state (term, voted_for, log)
    - Manages volatile state (commit_index, last_applied)
    - Handles state transitions (Follower/Candidate/Leader)
    - Manages election and heartbeat timers

    Thread Safety:
        All state access is protected by self._lock to ensure thread-safe
        operation when handling concurrent RPCs and timer events.

    Attributes:
        config: Cluster configuration (node ID, peers, timeouts)
        state: Current Raft state (Follower, Candidate, or Leader)
        persistent: Persistent state (term, voted_for, log)
        volatile: Volatile state (commit_index, last_applied)
        leader: Leader-specific state (next_index, match_index) - only when Leader
    """

    def __init__(self, config: RaftClusterConfig):
        """Initialize Raft node.

        Args:
            config: Cluster configuration with node ID, peers, and timeouts
        """
        self.config = config
        self.node_id = config.node_id

        # Raft state machine
        self.state = NodeState.FOLLOWER
        self.persistent = RaftPersistentState()
        self.volatile = RaftVolatileState()
        self.leader: Optional[RaftLeaderState] = None

        # Current leader tracking
        self.current_leader_id: Optional[str] = None

        # Thread safety
        self._lock = threading.RLock()

        # Timer management
        self._election_timer: Optional[threading.Timer] = None
        self._heartbeat_timer: Optional[threading.Timer] = None
        self._election_deadline: float = 0.0

        # Shutdown flag
        self._shutdown = False

        logger.info(
            f"Raft node {self.node_id} initialized in {self.state.value} state, "
            f"term={self.persistent.current_term}"
        )

    def start(self) -> None:
        """Start the Raft node.

        Initializes the node as a follower and starts the election timer.
        This method should be called after the node is created and before
        it begins processing RPCs.
        """
        with self._lock:
            self._become_follower(self.persistent.current_term)
            logger.info(f"Raft node {self.node_id} started")

    def stop(self) -> None:
        """Stop the Raft node and clean up resources.

        Cancels all timers and marks the node as shutdown.
        """
        with self._lock:
            self._shutdown = True
            self._cancel_timers()
            logger.info(f"Raft node {self.node_id} stopped")

    # =========================================================================
    # State Machine Transitions
    # =========================================================================

    def _become_follower(self, term: int) -> None:
        """Transition to Follower state.

        Args:
            term: The term to transition to (must be >= current term)
        """
        logger.info(
            f"Node {self.node_id}: Transitioning to FOLLOWER "
            f"(term {self.persistent.current_term} -> {term})"
        )

        self.state = NodeState.FOLLOWER
        self.persistent.current_term = term
        self.persistent.voted_for = None
        self.leader = None
        self.current_leader_id = None

        # Reset election timer
        self._reset_election_timer()

        # Cancel heartbeat timer (only leaders send heartbeats)
        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

    def _become_candidate(self) -> None:
        """Transition to Candidate state and start election.

        This is called when the election timer expires and no heartbeat
        has been received from the leader. The node increments its term,
        votes for itself, and will send RequestVote RPCs to peers.
        """
        self.state = NodeState.CANDIDATE
        self.persistent.current_term += 1
        self.persistent.voted_for = self.node_id
        self.current_leader_id = None

        logger.info(
            f"Node {self.node_id}: Transitioning to CANDIDATE "
            f"(term={self.persistent.current_term})"
        )

        # Reset election timer with new random timeout
        self._reset_election_timer()

        # Cancel heartbeat timer (candidates don't send heartbeats)
        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

        # Note: Actual RequestVote RPC sending will be implemented in Step 2

    def _become_leader(self) -> None:
        """Transition to Leader state.

        This is called after winning an election (receiving votes from
        a majority of nodes). The leader initializes its leader state
        and begins sending heartbeats to maintain leadership.
        """
        logger.info(
            f"Node {self.node_id}: Transitioning to LEADER "
            f"(term={self.persistent.current_term})"
        )

        self.state = NodeState.LEADER
        self.current_leader_id = self.node_id

        # Initialize leader state
        # next_index: optimistically assume followers have all entries
        last_log_index = len(self.persistent.log)
        self.leader = RaftLeaderState(
            next_index={node.node_id: last_log_index + 1 for node in self.config.get_peer_nodes()},
            match_index={node.node_id: 0 for node in self.config.get_peer_nodes()},
        )

        # Cancel election timer (leaders don't hold elections)
        if self._election_timer:
            self._election_timer.cancel()
            self._election_timer = None

        # Start sending heartbeats
        self._reset_heartbeat_timer()

        # Note: Actual heartbeat sending will be implemented in Step 3

    # =========================================================================
    # Timer Management
    # =========================================================================

    def _reset_election_timer(self) -> None:
        """Reset the election timeout timer.

        The election timeout is randomized between min and max values to
        reduce the likelihood of split votes (multiple candidates starting
        elections at the same time).

        When the timer expires, the node will transition to Candidate state
        and start an election (if it's a Follower or Candidate).
        """
        # Cancel existing timer
        if self._election_timer:
            self._election_timer.cancel()

        # Don't start new timer if shutting down
        if self._shutdown:
            return

        # Randomized timeout (prevents split votes)
        timeout_ms = random.randint(
            self.config.election_timeout_min_ms,
            self.config.election_timeout_max_ms,
        )
        timeout_seconds = timeout_ms / 1000.0

        # Set deadline for logging/debugging
        self._election_deadline = time.time() + timeout_seconds

        # Start new timer
        self._election_timer = threading.Timer(timeout_seconds, self._on_election_timeout)
        self._election_timer.daemon = True
        self._election_timer.start()

        logger.debug(
            f"Node {self.node_id}: Election timer reset to {timeout_ms}ms "
            f"(state={self.state.value})"
        )

    def _on_election_timeout(self) -> None:
        """Handle election timeout.

        This is called when the election timer expires without receiving
        a heartbeat from the leader. Followers and Candidates will start
        a new election.
        """
        with self._lock:
            if self._shutdown:
                return

            # Only Followers and Candidates start elections
            if self.state in (NodeState.FOLLOWER, NodeState.CANDIDATE):
                logger.info(
                    f"Node {self.node_id}: Election timeout in {self.state.value} state "
                    f"(term={self.persistent.current_term})"
                )
                self._become_candidate()
                # Note: RequestVote RPC sending will be implemented in Step 2

    def _reset_heartbeat_timer(self) -> None:
        """Reset the heartbeat timer (leaders only).

        Leaders send periodic heartbeats (empty AppendEntries RPCs) to
        prevent followers from starting elections.
        """
        # Only leaders send heartbeats
        if self.state != NodeState.LEADER:
            return

        # Cancel existing timer
        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()

        # Don't start new timer if shutting down
        if self._shutdown:
            return

        timeout_seconds = self.config.heartbeat_interval_ms / 1000.0

        # Start new timer
        self._heartbeat_timer = threading.Timer(timeout_seconds, self._on_heartbeat_timeout)
        self._heartbeat_timer.daemon = True
        self._heartbeat_timer.start()

        logger.debug(f"Node {self.node_id}: Heartbeat timer reset")

    def _on_heartbeat_timeout(self) -> None:
        """Handle heartbeat timeout (leaders only).

        This is called periodically for leaders to send heartbeats to
        all followers to maintain leadership and prevent elections.
        """
        with self._lock:
            if self._shutdown or self.state != NodeState.LEADER:
                return

            logger.debug(
                f"Node {self.node_id}: Heartbeat timeout, sending heartbeats "
                f"(term={self.persistent.current_term})"
            )

            # Reset timer for next heartbeat
            self._reset_heartbeat_timer()

            # Note: Actual heartbeat (AppendEntries) sending will be implemented in Step 3

    def _cancel_timers(self) -> None:
        """Cancel all active timers."""
        if self._election_timer:
            self._election_timer.cancel()
            self._election_timer = None

        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

    # =========================================================================
    # State Inspection (for testing and debugging)
    # =========================================================================

    def get_state(self) -> NodeState:
        """Get current Raft state (Follower, Candidate, or Leader).

        Returns:
            Current node state
        """
        with self._lock:
            return self.state

    def get_term(self) -> int:
        """Get current term.

        Returns:
            Current term number
        """
        with self._lock:
            return self.persistent.current_term

    def get_leader_id(self) -> Optional[str]:
        """Get current leader's node ID (if known).

        Returns:
            Leader's node ID, or None if no leader is known
        """
        with self._lock:
            return self.current_leader_id

    def is_leader(self) -> bool:
        """Check if this node is the current leader.

        Returns:
            True if this node is the leader, False otherwise
        """
        with self._lock:
            return self.state == NodeState.LEADER
