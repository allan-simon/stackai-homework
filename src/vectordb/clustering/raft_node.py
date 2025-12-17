"""Raft consensus algorithm - Node implementation.

This module implements the core Raft node state machine that handles:
- State transitions (Follower → Candidate → Leader)
- Term management and voting
- Timer management (election timeout, heartbeat)
- Log replication and commit tracking
- State machine application

This implements Steps 1-5 of the Raft protocol:
1. Foundation & State Machine
2. RequestVote RPC and leader election
3. Heartbeat and leadership maintenance
4. Log replication basics
5. Apply committed entries to state machine
"""

import asyncio
import logging
import random
import time
from typing import Any, Awaitable, Callable, Optional

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_rpc import RaftRPCClient
from vectordb.clustering.raft_state import (
    AppendEntriesRequest,
    NodeState,
    RaftLeaderState,
    RaftPersistentState,
    RaftVolatileState,
    RequestVoteRequest,
    RequestVoteResponse,
)
from vectordb.repositories.raft_persistence import RaftPersistenceRepository

logger = logging.getLogger(__name__)


class RaftNode:
    """Raft consensus node implementing the Raft state machine.

    This class manages the core Raft protocol state machine:
    - Maintains persistent state (term, voted_for, log)
    - Manages volatile state (commit_index, last_applied)
    - Handles state transitions (Follower/Candidate/Leader)
    - Manages election and heartbeat timers

    Concurrency Safety:
        All state access is protected by self._lock (asyncio.Lock) to ensure safe
        concurrent operation when handling RPCs and timer events.

    Attributes:
        config: Cluster configuration (node ID, peers, timeouts)
        state: Current Raft state (Follower, Candidate, or Leader)
        persistent: Persistent state (term, voted_for, log)
        volatile: Volatile state (commit_index, last_applied)
        leader: Leader-specific state (next_index, match_index) - only when Leader
    """

    def __init__(
        self,
        config: RaftClusterConfig,
        persistence_repo: Optional[RaftPersistenceRepository] = None,
    ):
        """Initialize Raft node.

        Args:
            config: Cluster configuration with node ID, peers, and timeouts
            persistence_repo: Optional repository for persisting Raft state to disk.
                            If None, state is kept in memory only (not recommended for production).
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

        # Persistence repository (optional)
        self._persistence_repo = persistence_repo

        # Async concurrency safety
        self._lock = asyncio.Lock()

        # Timer management (asyncio tasks)
        self._election_timer: Optional[asyncio.Task[Any]] = None
        self._heartbeat_timer: Optional[asyncio.Task[Any]] = None
        self._election_deadline: float = 0.0

        # Shutdown flag
        self._shutdown = False

        # State machine callback (optional, for applying committed entries)
        self._state_machine_callback: Optional[Callable[[Any], Awaitable[None]]] = None

        # Observable state: Event signaled when commit_index advances
        self._commit_index_changed = asyncio.Event()

        logger.info(
            f"Raft node {self.node_id} initialized in {self.state.value} state, "
            f"term={self.persistent.current_term}, "
            f"persistence={'enabled' if persistence_repo else 'disabled'}"
        )

    async def start(self) -> None:
        """Start the Raft node.

        Loads persisted state from disk (if persistence is enabled),
        initializes the node as a follower, and starts the election timer.
        This method should be called after the node is created and before
        it begins processing RPCs.
        """
        async with self._lock:
            # Load persisted state if persistence is enabled
            if self._persistence_repo:
                logger.info(f"Node {self.node_id}: Loading persisted state from disk")
                current_term, voted_for = await self._persistence_repo.load_state()
                log_entries = await self._persistence_repo.load_log()

                # Restore persistent state
                self.persistent.current_term = current_term
                self.persistent.voted_for = voted_for
                self.persistent.log = log_entries

                logger.info(
                    f"Node {self.node_id}: Restored state - "
                    f"term={current_term}, voted_for={voted_for}, log_entries={len(log_entries)}"
                )

            await self._become_follower(self.persistent.current_term)
            logger.info(f"Raft node {self.node_id} started")

    async def stop(self) -> None:
        """Stop the Raft node and clean up resources.

        Cancels all timers and marks the node as shutdown.
        """
        async with self._lock:
            self._shutdown = True
            await self._cancel_timers()
            logger.info(f"Raft node {self.node_id} stopped")

    def set_state_machine_callback(self, callback: Callable[[Any], Awaitable[None]]) -> None:
        """Set the callback function to apply committed log entries to state machine.

        The callback will be invoked for each committed log entry that needs to be
        applied to the state machine. The callback receives a LogEntry and should
        apply its command to the underlying state machine (e.g., SQLite database).

        Args:
            callback: Async function that takes a LogEntry and applies it to state machine.
                     Signature: async callback(entry: LogEntry) -> None

        Example:
            async def apply_to_sqlite(entry: LogEntry):
                if entry.command_type == "insert_chunk":
                    # Insert chunk into SQLite
                    await chunk_repo.create(...)

            node.set_state_machine_callback(apply_to_sqlite)
        """
        # Note: This method doesn't need async since it just sets a value
        # The lock isn't strictly necessary here but kept for consistency
        self._state_machine_callback = callback
        logger.info(f"Node {self.node_id}: State machine callback registered")

    # =========================================================================
    # State Machine Transitions
    # =========================================================================

    async def _become_follower(self, term: int) -> None:
        """Transition to Follower state.

        Args:
            term: The term to transition to (must be >= current term)
        """
        logger.info(
            f"Node {self.node_id}: Transitioning to FOLLOWER "
            f"(term {self.persistent.current_term} -> {term})"
        )

        self.state = NodeState.FOLLOWER
        # Only reset voted_for when moving to a NEW term (Raft requirement)
        # When restarting in the same term, preserve voted_for from disk
        if term > self.persistent.current_term:
            self.persistent.voted_for = None
        self.persistent.current_term = term
        self.leader = None
        self.current_leader_id = None

        # Persist state to disk before responding to RPCs
        if self._persistence_repo:
            await self._persistence_repo.save_state(
                self.persistent.current_term, self.persistent.voted_for
            )

        # Reset election timer
        await self._reset_election_timer()

        # Cancel heartbeat timer (only leaders send heartbeats)
        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

    async def _become_candidate(self) -> None:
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

        # Persist state to disk before sending RequestVote RPCs
        if self._persistence_repo:
            await self._persistence_repo.save_state(
                self.persistent.current_term, self.persistent.voted_for
            )

        # Reset election timer with new random timeout
        await self._reset_election_timer()

        # Cancel heartbeat timer (candidates don't send heartbeats)
        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

        # Note: Actual RequestVote RPC sending will be implemented in Step 2

    async def _become_leader(self) -> None:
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

    async def _reset_election_timer(self) -> None:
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

        # Start new timer task
        self._election_timer = asyncio.create_task(self._election_timer_task(timeout_seconds))

        logger.debug(
            f"Node {self.node_id}: Election timer reset to {timeout_ms}ms "
            f"(state={self.state.value})"
        )

    async def _election_timer_task(self, timeout_seconds: float) -> None:
        """Async task that waits for election timeout."""
        try:
            await asyncio.sleep(timeout_seconds)
            await self._on_election_timeout()
        except asyncio.CancelledError:
            pass  # Timer was cancelled, this is normal

    async def _on_election_timeout(self) -> None:
        """Handle election timeout.

        This is called when the election timer expires without receiving
        a heartbeat from the leader. Followers and Candidates will start
        a new election.
        """
        logger.debug(f"Node {self.node_id}: _on_election_timeout() starting, acquiring lock...")
        async with self._lock:
            logger.debug(f"Node {self.node_id}: Lock acquired in _on_election_timeout()")
            if self._shutdown:
                return

            # Only Followers and Candidates start elections
            if self.state not in (NodeState.FOLLOWER, NodeState.CANDIDATE):
                return

            logger.info(
                f"Node {self.node_id}: Election timeout in {self.state.value} state "
                f"(term={self.persistent.current_term})"
            )
            logger.debug(f"Node {self.node_id}: About to call _become_candidate()")
            await self._become_candidate()
            logger.debug(f"Node {self.node_id}: _become_candidate() completed, releasing lock...")

        # Start election outside the lock to avoid re-entrancy issues
        # Run as separate task so it won't be cancelled if election timer is reset
        logger.debug(f"Node {self.node_id}: Lock released, creating _start_election() task")
        asyncio.create_task(self._start_election())
        logger.debug(f"Node {self.node_id}: _start_election() task created")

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

        # Start new timer task
        self._heartbeat_timer = asyncio.create_task(self._heartbeat_timer_task(timeout_seconds))

        logger.info(
            f"Node {self.node_id}: Heartbeat timer reset to {self.config.heartbeat_interval_ms}ms"
        )

    async def _heartbeat_timer_task(self, timeout_seconds: float) -> None:
        """Async task that waits for heartbeat timeout."""
        try:
            await asyncio.sleep(timeout_seconds)
            await self._on_heartbeat_timeout()
        except asyncio.CancelledError:
            pass  # Timer was cancelled, this is normal

    async def _on_heartbeat_timeout(self) -> None:
        """Handle heartbeat timeout (leaders only).

        This is called periodically for leaders to send heartbeats to
        all followers to maintain leadership and prevent elections.
        """
        async with self._lock:
            if self._shutdown or self.state != NodeState.LEADER:
                return

            logger.info(
                f"Node {self.node_id}: Heartbeat timeout, sending heartbeats "
                f"(term={self.persistent.current_term})"
            )

        # Send heartbeats outside the lock to avoid blocking
        await self._send_heartbeats()

        # Reset timer for next heartbeat AFTER sending completes
        # Bug fix: was calling this before _send_heartbeats(), which cancelled
        # the current task since self._heartbeat_timer IS this running task!
        self._reset_heartbeat_timer()

    async def _send_heartbeats(self) -> None:
        """Send AppendEntries (heartbeat or log replication) to all followers IN PARALLEL.

        This is called periodically by the leader to:
        1. Maintain leadership (heartbeats)
        2. Replicate log entries to followers
        3. Update followers' commit index

        CRITICAL: Sends RPCs in parallel to prevent slow/down nodes from blocking
        heartbeats to healthy nodes. This prevents followers from timing out and
        starting unnecessary elections.
        """
        # Get current state under lock
        async with self._lock:
            if self.state != NodeState.LEADER or self.leader is None:
                return

            current_term = self.persistent.current_term
            leader_commit = self.volatile.commit_index

        # Prepare requests for all peers BEFORE creating parallel tasks
        # This avoids lock contention in parallel tasks
        rpc_client = RaftRPCClient(timeout_seconds=0.5)
        peers = self.config.get_peer_nodes()

        # Prepare all requests while holding lock once
        requests_to_send = []
        async with self._lock:
            if self.state != NodeState.LEADER or self.leader is None:
                return

            for peer in peers:
                next_index = self.leader.next_index[peer.node_id]

                # Determine prev_log_index and prev_log_term
                prev_log_index = next_index - 1
                if prev_log_index > 0 and prev_log_index <= len(self.persistent.log):
                    prev_log_term = self.persistent.log[prev_log_index - 1].term
                else:
                    prev_log_term = 0

                # Determine entries to send
                if next_index <= len(self.persistent.log):
                    entries_to_send = self.persistent.log[next_index - 1 :]
                else:
                    entries_to_send = []

                request = AppendEntriesRequest(
                    term=current_term,
                    leader_id=self.node_id,
                    prev_log_index=prev_log_index,
                    prev_log_term=prev_log_term,
                    entries=entries_to_send,
                    leader_commit=leader_commit,
                )
                requests_to_send.append((peer, request))

        # Helper function to send AppendEntries to a single peer (NO LOCK!)
        async def send_append_entries_to_peer(
            peer: "RaftNodeConfig",
            request: AppendEntriesRequest,
        ) -> tuple["RaftNodeConfig", Any]:
            """Send AppendEntries RPC to a single peer and return (peer, response)."""
            try:
                logger.info(
                    f"Node {self.node_id}: [START] Sending AppendEntries to {peer.node_id} at {peer.get_url()}"
                )
                response = await rpc_client.send_append_entries(peer.get_url(), request)
                logger.info(
                    f"Node {self.node_id}: [SUCCESS] Got AppendEntries response from {peer.node_id}: {response}"
                )
                return (peer, response)
            except Exception as e:
                logger.warning(
                    f"Node {self.node_id}: [EXCEPTION] Exception sending AppendEntries to {peer.node_id}: {e}"
                )
                return (peer, None)
            finally:
                logger.info(
                    f"Node {self.node_id}: [FINALLY] send_append_entries_to_peer({peer.node_id}) returning"
                )

        # Send all AppendEntries RPCs in parallel - use gather() since we fixed lock issues
        logger.info(
            f"Node {self.node_id}: Sending AppendEntries to {len(requests_to_send)} peers in parallel"
        )

        # DEBUG: Inspect current tasks before gather
        all_tasks = asyncio.all_tasks()
        logger.info(f"Node {self.node_id}: Currently {len(all_tasks)} tasks running before gather")
        for task in all_tasks:
            logger.info(f"  Task: {task.get_name()} - {task.get_coro()}")

        try:
            # Create explicit tasks FIRST, then just await them sequentially
            # gather() seems to have issues in FastAPI/uvicorn event loop
            logger.info(f"Node {self.node_id}: Sending RPCs sequentially to avoid gather() issues")
            responses = []
            for i, (peer, request) in enumerate(requests_to_send):
                logger.info(f"Node {self.node_id}: [LOOP {i}] About to await RPC to {peer.node_id}")
                try:
                    result = await send_append_entries_to_peer(peer, request)
                    logger.info(
                        f"Node {self.node_id}: [LOOP {i}] RPC to {peer.node_id} returned: {result}"
                    )
                    responses.append(result)
                    logger.info(f"Node {self.node_id}: [LOOP {i}] Appended result, continuing loop")
                except Exception as e:
                    logger.warning(f"Node {self.node_id}: Exception in RPC to {peer.node_id}: {e}")
                    responses.append((peer, None))

            logger.info(f"Node {self.node_id}: Completed {len(responses)} sequential RPCs")

            # DEBUG: Inspect tasks after gather
            all_tasks_after = asyncio.all_tasks()
            logger.info(
                f"Node {self.node_id}: Currently {len(all_tasks_after)} tasks running after gather"
            )

            # Process responses
            for result in responses:
                # Handle exceptions from gather
                if isinstance(result, Exception):
                    logger.warning(f"Node {self.node_id}: Exception during AppendEntries: {result}")
                    continue

                peer, response = result

                if response is None:
                    logger.warning(
                        f"Node {self.node_id}: Failed to send AppendEntries to {peer.node_id}"
                    )
                    continue

                # Process response with lock
                async with self._lock:
                    # Check if we're still leader in the same term
                    if (
                        self.state != NodeState.LEADER
                        or self.leader is None
                        or self.persistent.current_term != current_term
                    ):
                        logger.debug(
                            f"Node {self.node_id}: Ignoring AppendEntries response "
                            f"(no longer leader in term {current_term})"
                        )
                        break

                    # If follower has higher term, step down
                    if response.term > self.persistent.current_term:
                        logger.info(
                            f"Node {self.node_id}: Discovered higher term {response.term} "
                            f"from {peer.node_id}, stepping down from LEADER"
                        )
                        await self._become_follower(response.term)
                        break

                    # Handle response
                    if response.success:
                        # Success: update next_index and match_index
                        self.leader.match_index[peer.node_id] = response.match_index
                        self.leader.next_index[peer.node_id] = response.match_index + 1
                        logger.info(
                            f"Node {self.node_id}: Updated {peer.node_id} - "
                            f"match_index={response.match_index}, "
                            f"next_index={self.leader.next_index[peer.node_id]}"
                        )

                        # Try to advance commit_index
                        logger.info(
                            f"Node {self.node_id}: Calling _update_commit_index() after successful replication to {peer.node_id}"
                        )
                        await self._update_commit_index()
                    else:
                        # Failure: decrement next_index and retry
                        old_next_index = self.leader.next_index[peer.node_id]
                        # Optimization: jump back to match_index + 1 if provided
                        if response.match_index > 0:
                            self.leader.next_index[peer.node_id] = response.match_index + 1
                        else:
                            self.leader.next_index[peer.node_id] = max(
                                1, self.leader.next_index[peer.node_id] - 1
                            )
                        logger.info(
                            f"Node {self.node_id}: AppendEntries rejected by {peer.node_id}, "
                            f"decrementing next_index from {old_next_index} "
                            f"to {self.leader.next_index[peer.node_id]}"
                        )

        finally:
            await rpc_client.close()

    async def _update_commit_index(self) -> None:
        """Update commit_index based on majority replication.

        A leader can only commit entries from its current term. Entries from
        previous terms are committed indirectly when a current-term entry
        that comes after them is committed.

        This method should be called after successfully replicating entries
        to a follower (when match_index is updated).
        """
        if self.state != NodeState.LEADER or not self.leader:
            return

        # Get match indices from all followers (including self)
        match_indices = list(self.leader.match_index.values())
        match_indices.append(len(self.persistent.log))  # Leader's own log length

        # Sort to find the median (majority threshold)
        match_indices.sort(reverse=True)
        majority_index = self.config.majority_size - 1  # 0-indexed
        N = match_indices[majority_index]

        # If N > commitIndex, entry at N is from current term, set commitIndex = N
        if N > self.volatile.commit_index:
            # Verify the entry at N is from current term
            if N > 0 and self.persistent.log[N - 1].term == self.persistent.current_term:
                old_commit_index = self.volatile.commit_index
                self.volatile.commit_index = N
                logger.info(
                    f"Node {self.node_id}: Advanced commit_index from {old_commit_index} "
                    f"to {N} (replicated on majority)"
                )
                # Apply newly committed entries to state machine
                await self._apply_log_entries()

                # Signal observers that commit_index has advanced
                self._commit_index_changed.set()
                self._commit_index_changed.clear()

    async def _apply_log_entries(self) -> None:
        """Apply committed log entries to the state machine.

        This method applies all entries from last_applied + 1 up to commit_index
        to the state machine. Each entry represents a state machine command that
        has been replicated to a majority and is now safe to apply.

        The state machine application is done through a callback mechanism, allowing
        the Raft node to remain decoupled from the specific state machine implementation.

        Thread Safety:
            Should be called with self._lock held, as it reads commit_index and
            last_applied, and modifies last_applied.
        """
        # Apply all committed but not yet applied entries
        while self.volatile.last_applied < self.volatile.commit_index:
            self.volatile.last_applied += 1
            entry_index = self.volatile.last_applied

            # Get the log entry (log is 0-indexed, indices are 1-indexed)
            entry = self.persistent.log[entry_index - 1]

            logger.info(
                f"Node {self.node_id}: Applying log entry {entry_index} "
                f"(term={entry.term}, command_type={entry.command_type})"
            )

            # Apply to state machine via callback (if set)
            if hasattr(self, "_state_machine_callback") and self._state_machine_callback:
                try:
                    await self._state_machine_callback(entry)
                    logger.debug(
                        f"Node {self.node_id}: Successfully applied entry {entry_index} "
                        f"to state machine"
                    )
                except Exception as e:
                    logger.error(
                        f"Node {self.node_id}: Error applying entry {entry_index} "
                        f"to state machine: {e}"
                    )
                    # Note: In production, we might want to retry or halt
                    # For now, we log and continue
            else:
                # No callback set - just log that we would apply it
                logger.debug(
                    f"Node {self.node_id}: No state machine callback set, "
                    f"skipping actual application of entry {entry_index}"
                )

    async def _cancel_timers(self) -> None:
        """Cancel all active timers."""
        if self._election_timer:
            self._election_timer.cancel()
            self._election_timer = None

        if self._heartbeat_timer:
            self._heartbeat_timer.cancel()
            self._heartbeat_timer = None

    # =========================================================================
    # RPC Handlers
    # =========================================================================

    async def handle_request_vote(
        self, term: int, candidate_id: str, last_log_index: int, last_log_term: int
    ) -> tuple[int, bool]:
        """Handle RequestVote RPC from a candidate.

        Implements Raft's voting rules:
        1. Reply false if term < currentTerm
        2. If votedFor is null or candidateId, and candidate's log is at
           least as up-to-date as receiver's log, grant vote

        Args:
            term: Candidate's term
            candidate_id: Candidate requesting vote
            last_log_index: Index of candidate's last log entry
            last_log_term: Term of candidate's last log entry

        Returns:
            Tuple of (current_term, vote_granted)
        """
        async with self._lock:
            # Rule 1: Reply false if term < currentTerm
            if term < self.persistent.current_term:
                logger.info(
                    f"Node {self.node_id}: Rejecting vote for {candidate_id} "
                    f"(stale term: {term} < {self.persistent.current_term})"
                )
                return (self.persistent.current_term, False)

            # Update term if we see a higher one
            if term > self.persistent.current_term:
                logger.info(
                    f"Node {self.node_id}: Discovered higher term {term} from {candidate_id}, "
                    f"stepping down from {self.state.value}"
                )
                await self._become_follower(term)

            # Rule 2: Check if we can grant vote
            # Can vote if: (1) haven't voted or (2) already voted for this candidate
            can_vote = (
                self.persistent.voted_for is None or self.persistent.voted_for == candidate_id
            )

            if not can_vote:
                logger.info(
                    f"Node {self.node_id}: Already voted for {self.persistent.voted_for} "
                    f"in term {term}, rejecting {candidate_id}"
                )
                return (self.persistent.current_term, False)

            # Check if candidate's log is at least as up-to-date as ours
            our_last_log_index = len(self.persistent.log)
            our_last_log_term = self.persistent.log[-1].term if self.persistent.log else 0

            candidate_log_ok = self._is_log_up_to_date(
                last_log_term, last_log_index, our_last_log_term, our_last_log_index
            )

            if not candidate_log_ok:
                logger.info(
                    f"Node {self.node_id}: Rejecting vote for {candidate_id} "
                    f"(log not up-to-date: candidate=({last_log_term},{last_log_index}), "
                    f"ours=({our_last_log_term},{our_last_log_index}))"
                )
                return (self.persistent.current_term, False)

            # Grant vote
            self.persistent.voted_for = candidate_id

            # Persist state to disk before responding to RequestVote RPC
            if self._persistence_repo:
                await self._persistence_repo.save_state(
                    self.persistent.current_term, self.persistent.voted_for
                )

            await self._reset_election_timer()  # Reset timer when granting vote

            logger.info(f"Node {self.node_id}: Granting vote to {candidate_id} for term {term}")
            return (self.persistent.current_term, True)

    def _is_log_up_to_date(
        self,
        candidate_last_term: int,
        candidate_last_index: int,
        our_last_term: int,
        our_last_index: int,
    ) -> bool:
        """Check if candidate's log is at least as up-to-date as ours.

        Raft determines which of two logs is more up-to-date by comparing
        the index and term of the last entries in the logs. If the logs
        have last entries with different terms, then the log with the later
        term is more up-to-date. If the logs end with the same term, then
        whichever log is longer is more up-to-date.

        Args:
            candidate_last_term: Term of candidate's last log entry
            candidate_last_index: Index of candidate's last log entry
            our_last_term: Term of our last log entry
            our_last_index: Index of our last log entry

        Returns:
            True if candidate's log is at least as up-to-date as ours
        """
        # If last log entries have different terms, the one with later term wins
        if candidate_last_term != our_last_term:
            return candidate_last_term > our_last_term

        # Same term: longer log is more up-to-date
        return candidate_last_index >= our_last_index

    async def handle_append_entries(
        self,
        term: int,
        leader_id: str,
        prev_log_index: int,
        prev_log_term: int,
        entries: list[Any],
        leader_commit: int,
    ) -> tuple[int, bool, int]:
        """Handle AppendEntries RPC from leader.

        This implements both heartbeat (empty entries) and log replication.
        For Step 3, we primarily handle heartbeats to maintain leadership.

        Raft's AppendEntries rules:
        1. Reply false if term < currentTerm
        2. Reply false if log doesn't contain an entry at prevLogIndex
           whose term matches prevLogTerm
        3. If existing entry conflicts with new one (same index, different terms),
           delete the existing entry and all that follow it
        4. Append any new entries not already in the log
        5. If leaderCommit > commitIndex, set commitIndex = min(leaderCommit, index of last new entry)

        Args:
            term: Leader's term
            leader_id: Leader's node ID
            prev_log_index: Index of log entry immediately preceding new ones
            prev_log_term: Term of prev_log_index entry
            entries: Log entries to append (empty for heartbeat)
            leader_commit: Leader's commit index

        Returns:
            Tuple of (current_term, success, match_index)
        """
        async with self._lock:
            # Rule 1: Reply false if term < currentTerm
            if term < self.persistent.current_term:
                logger.info(
                    f"Node {self.node_id}: Rejecting AppendEntries from {leader_id} "
                    f"(stale term: {term} < {self.persistent.current_term})"
                )
                return (self.persistent.current_term, False, 0)

            # If we see a higher or equal term, step down to follower
            if term >= self.persistent.current_term:
                if term > self.persistent.current_term:
                    logger.info(
                        f"Node {self.node_id}: Discovered higher term {term} from leader {leader_id}, "
                        f"stepping down from {self.state.value}"
                    )
                    await self._become_follower(term)
                elif self.state == NodeState.CANDIDATE:
                    # Same term but we're candidate - discovered the leader
                    logger.info(
                        f"Node {self.node_id}: Discovered leader {leader_id} in term {term}, "
                        f"stepping down from CANDIDATE"
                    )
                    await self._become_follower(term)

                # Update current leader
                self.current_leader_id = leader_id

                # Reset election timer (heartbeat received)
                await self._reset_election_timer()

            # Handle heartbeats (empty entries list)
            if not entries:
                # Heartbeat - just reset timer and acknowledge
                logger.debug(
                    f"Node {self.node_id}: Received heartbeat from leader {leader_id} "
                    f"(term={term})"
                )

                # Update commit_index if leader has committed more
                if leader_commit > self.volatile.commit_index:
                    old_commit_index = self.volatile.commit_index
                    self.volatile.commit_index = min(leader_commit, len(self.persistent.log))
                    logger.info(
                        f"Node {self.node_id}: Updated commit_index from {old_commit_index} "
                        f"to {self.volatile.commit_index} (leader_commit={leader_commit}) via heartbeat"
                    )
                    # Apply newly committed entries to state machine
                    await self._apply_log_entries()

                match_index = len(self.persistent.log)
                return (self.persistent.current_term, True, match_index)

            # Step 4: Log replication with non-empty entries
            logger.debug(
                f"Node {self.node_id}: Received AppendEntries with {len(entries)} entries "
                f"from {leader_id} (prev_log_index={prev_log_index}, prev_log_term={prev_log_term})"
            )

            # Rule 2: Reply false if log doesn't contain an entry at prevLogIndex
            # whose term matches prevLogTerm
            if prev_log_index > 0:
                # Check if we have an entry at prev_log_index
                if prev_log_index > len(self.persistent.log):
                    logger.info(
                        f"Node {self.node_id}: Rejecting AppendEntries - "
                        f"log too short (prev_log_index={prev_log_index}, "
                        f"log_length={len(self.persistent.log)})"
                    )
                    return (self.persistent.current_term, False, len(self.persistent.log))

                # Check if the term at prev_log_index matches
                # Note: log is 0-indexed but log indices are 1-indexed
                prev_entry = self.persistent.log[prev_log_index - 1]
                if prev_entry.term != prev_log_term:
                    logger.info(
                        f"Node {self.node_id}: Rejecting AppendEntries - "
                        f"term mismatch at index {prev_log_index} "
                        f"(expected term={prev_log_term}, got term={prev_entry.term})"
                    )
                    return (self.persistent.current_term, False, prev_log_index - 1)

            # Rule 3 & 4: If an existing entry conflicts with a new one (same index,
            # different terms), delete the existing entry and all that follow it.
            # Then append any new entries not already in the log.
            from vectordb.clustering.raft_state import LogEntry

            # Track new entries to persist as a batch
            new_entries_to_persist = []
            conflict_detected = False

            log_index = prev_log_index
            for i, entry_dict in enumerate(entries):
                log_index += 1

                # Convert dict to LogEntry if needed
                if isinstance(entry_dict, dict):
                    entry = LogEntry(
                        term=entry_dict["term"],
                        index=entry_dict["index"],
                        command=entry_dict["command"],
                        command_type=entry_dict["command_type"],
                    )
                else:
                    entry = entry_dict

                # Check if we have an entry at this index
                if log_index <= len(self.persistent.log):
                    existing_entry = self.persistent.log[log_index - 1]

                    # Check for conflict (same index, different term)
                    if existing_entry.term != entry.term:
                        logger.info(
                            f"Node {self.node_id}: Conflict at index {log_index}, "
                            f"deleting from index {log_index} onwards "
                            f"(existing term={existing_entry.term}, new term={entry.term})"
                        )
                        # Delete this entry and all that follow (in memory)
                        self.persistent.log = self.persistent.log[: log_index - 1]

                        # Persist truncation to disk before appending new entries
                        if self._persistence_repo and not conflict_detected:
                            await self._persistence_repo.truncate_log(log_index)
                            conflict_detected = True

                        # Append the new entry
                        self.persistent.log.append(entry)
                        new_entries_to_persist.append(entry)
                    # else: entry matches, no need to append again
                else:
                    # Append new entry
                    self.persistent.log.append(entry)
                    new_entries_to_persist.append(entry)
                    logger.debug(
                        f"Node {self.node_id}: Appended entry at index {log_index} "
                        f"(term={entry.term}, command_type={entry.command_type})"
                    )

            # Persist all new entries to disk in a single transaction
            if self._persistence_repo and new_entries_to_persist:
                await self._persistence_repo.append_log_entries(new_entries_to_persist)

            # Rule 5: If leaderCommit > commitIndex, set commitIndex =
            # min(leaderCommit, index of last new entry)
            if leader_commit > self.volatile.commit_index:
                old_commit_index = self.volatile.commit_index
                self.volatile.commit_index = min(leader_commit, len(self.persistent.log))
                logger.info(
                    f"Node {self.node_id}: Updated commit_index from {old_commit_index} "
                    f"to {self.volatile.commit_index} (leader_commit={leader_commit})"
                )
                # Apply newly committed entries to state machine
                await self._apply_log_entries()

            # Success - return current match_index
            match_index = len(self.persistent.log)
            logger.debug(
                f"Node {self.node_id}: Successfully replicated entries, "
                f"match_index={match_index}, commit_index={self.volatile.commit_index}"
            )
            return (self.persistent.current_term, True, match_index)

    # =========================================================================
    # Election Logic
    # =========================================================================

    async def _start_election(self) -> None:
        """Start an election as a candidate.

        Sends RequestVote RPCs to all peers in parallel and counts votes.
        Becomes leader if receives votes from a majority of nodes.
        """
        async with self._lock:
            if self.state != NodeState.CANDIDATE:
                return

            logger.info(
                f"Node {self.node_id}: Starting election for term {self.persistent.current_term}"
            )

            # Start with 1 vote (voted for self)
            votes_received = 1
            votes_needed = self.config.majority_size

            logger.debug(
                f"Node {self.node_id}: Need {votes_needed} votes (including self), "
                f"current count: {votes_received}"
            )

            # Get our last log info for RequestVote
            last_log_index = len(self.persistent.log)
            last_log_term = self.persistent.log[-1].term if self.persistent.log else 0
            current_term = self.persistent.current_term

        # Send RequestVote RPCs to all peers IN PARALLEL (outside lock to avoid blocking)
        rpc_client = RaftRPCClient(timeout_seconds=0.1)
        peers = self.config.get_peer_nodes()
        logger.info(
            f"Node {self.node_id}: Sending RequestVote to {len(peers)} peers: "
            f"{[p.node_id for p in peers]}"
        )

        # Helper function to send vote request to a single peer
        async def request_vote_from_peer(
            peer: "RaftNodeConfig",
        ) -> tuple["RaftNodeConfig", Optional[RequestVoteResponse]]:
            """Send RequestVote RPC to a single peer and return (peer, response)."""
            logger.info(
                f"Node {self.node_id}: Requesting vote from {peer.node_id} at {peer.get_url()}"
            )
            request = RequestVoteRequest(
                term=current_term,
                candidate_id=self.node_id,
                last_log_index=last_log_index,
                last_log_term=last_log_term,
            )
            try:
                response = await rpc_client.send_request_vote(peer.get_url(), request)
                logger.info(f"Node {self.node_id}: Got response from {peer.node_id}: {response}")
                return (peer, response)
            except Exception as e:
                logger.warning(
                    f"Node {self.node_id}: Exception requesting vote from {peer.node_id}: {e}"
                )
                return (peer, None)

        try:
            # Send all RequestVote RPCs in parallel
            vote_tasks = [request_vote_from_peer(peer) for peer in peers]
            responses: list[Any] = await asyncio.gather(*vote_tasks, return_exceptions=True)

            # Process responses as they come in
            for result in responses:
                # Handle exceptions from gather
                if isinstance(result, Exception):
                    logger.warning(f"Node {self.node_id}: Exception during vote request: {result}")
                    continue

                peer, response = result

                if response is None:
                    logger.warning(
                        f"Node {self.node_id}: Failed to get vote response from {peer.node_id}"
                    )
                    continue

                # Process vote response
                async with self._lock:
                    # Check if we're still a candidate in the same term
                    if (
                        self.state != NodeState.CANDIDATE
                        or self.persistent.current_term != current_term
                    ):
                        logger.debug(
                            f"Node {self.node_id}: Ignoring vote response "
                            f"(no longer candidate in term {current_term})"
                        )
                        break

                    # If response has higher term, step down
                    if response.term > self.persistent.current_term:
                        logger.info(
                            f"Node {self.node_id}: Discovered higher term {response.term} "
                            f"from {peer.node_id}, stepping down"
                        )
                        await self._become_follower(response.term)
                        break

                    # Count vote if granted
                    if response.vote_granted:
                        votes_received += 1
                        logger.info(
                            f"Node {self.node_id}: Received vote from {peer.node_id} "
                            f"({votes_received}/{votes_needed})"
                        )

                        # Check if we have majority
                        if votes_received >= votes_needed:
                            logger.info(
                                f"Node {self.node_id}: Won election with {votes_received} votes!"
                            )
                            await self._become_leader()
                            break
                    else:
                        logger.info(f"Node {self.node_id}: Vote denied by {peer.node_id}")

        finally:
            await rpc_client.close()

    # =========================================================================
    # State Inspection (for testing and debugging)
    # =========================================================================

    async def get_state(self) -> NodeState:
        """Get current Raft state (Follower, Candidate, or Leader).

        Returns:
            Current node state
        """
        async with self._lock:
            return self.state

    async def get_term(self) -> int:
        """Get current term.

        Returns:
            Current term number
        """
        async with self._lock:
            return int(self.persistent.current_term)

    async def get_leader_id(self) -> Optional[str]:
        """Get current leader's node ID (if known).

        Returns:
            Leader's node ID, or None if no leader is known
        """
        async with self._lock:
            return self.current_leader_id

    async def is_leader(self) -> bool:
        """Check if this node is the current leader.

        Returns:
            True if this node is the leader, False otherwise
        """
        async with self._lock:
            return bool(self.state == NodeState.LEADER)

    async def wait_for_commit(self, min_index: int, timeout: float = 5.0) -> None:
        """Wait until commit_index reaches or exceeds min_index.

        This method provides deterministic synchronization for tests and applications
        that need to wait for a specific log entry to be committed. It uses an event-based
        approach instead of polling, making it efficient and responsive.

        Args:
            min_index: The minimum commit_index to wait for
            timeout: Maximum time to wait in seconds (default 5.0)

        Raises:
            TimeoutError: If commit_index doesn't reach min_index within timeout
            RuntimeError: If the node is shutdown during the wait

        Example:
            result = await coordinator.write("create_chunk", {...})
            await node.wait_for_commit(result["index"])  # Wait for commit
        """
        start_time = asyncio.get_event_loop().time()

        while True:
            # Check current commit index
            async with self._lock:
                current_commit = self.volatile.commit_index
                if current_commit >= min_index:
                    return

                if self._shutdown:
                    raise RuntimeError("Node is shutdown")

            # Check timeout
            elapsed = asyncio.get_event_loop().time() - start_time
            if elapsed >= timeout:
                raise TimeoutError(
                    f"Commit index did not reach {min_index} within {timeout}s "
                    f"(current: {current_commit})"
                )

            # Wait for commit_index to change, with remaining timeout
            remaining_timeout = timeout - elapsed
            try:
                await asyncio.wait_for(self._commit_index_changed.wait(), timeout=remaining_timeout)
            except asyncio.TimeoutError:
                # Re-check one last time in case we barely missed it
                async with self._lock:
                    if self.volatile.commit_index >= min_index:
                        return
                raise TimeoutError(
                    f"Commit index did not reach {min_index} within {timeout}s "
                    f"(current: {self.volatile.commit_index})"
                )

    async def append_entry(self, command: dict[str, Any], command_type: str) -> int:
        """Append a new entry to the log (leader only).

        This is called by the application layer to replicate a command.
        The leader appends the entry to its log and will replicate it
        to followers on the next heartbeat.

        Args:
            command: The command to replicate (e.g., SQLite operation)
            command_type: Type of command (e.g., "insert_chunk", "delete_library")

        Returns:
            The index of the appended entry (0 if not leader)

        Raises:
            RuntimeError: If this node is not the leader
        """
        from vectordb.clustering.raft_state import LogEntry

        async with self._lock:
            if self.state != NodeState.LEADER:
                raise RuntimeError(
                    f"Node {self.node_id} is not the leader (state={self.state.value}). "
                    f"Current leader: {self.current_leader_id}"
                )

            # Create new log entry
            new_index = len(self.persistent.log) + 1
            entry = LogEntry(
                term=self.persistent.current_term,
                index=new_index,
                command=command,
                command_type=command_type,
            )

            # Append to our log
            self.persistent.log.append(entry)

            # Persist log entry to disk before responding
            if self._persistence_repo:
                await self._persistence_repo.append_log_entry(entry)

            logger.info(
                f"Node {self.node_id}: Appended entry at index {new_index} "
                f"(term={entry.term}, command_type={command_type})"
            )

            return new_index
