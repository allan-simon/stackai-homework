"""Raft consensus algorithm - State definitions and data structures.

This module defines the core state machine and data structures for the Raft
consensus protocol. Raft provides strong consistency through leader election
and log replication across a cluster of nodes.

References:
    - Raft Paper: https://raft.github.io/raft.pdf
    - Implementation follows the paper's algorithm design

Node States:
    - Follower: Passive node that replicates leader's log
    - Candidate: Node attempting to become leader
    - Leader: Active node handling all client requests and replication
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class NodeState(Enum):
    """Raft node states per the Raft consensus algorithm."""

    FOLLOWER = "follower"
    CANDIDATE = "candidate"
    LEADER = "leader"


@dataclass
class LogEntry:
    """A single entry in the Raft log.

    Each log entry represents a state machine command that will be applied
    once the entry is committed (replicated to a majority of nodes).

    Attributes:
        term: The term when the entry was created by the leader
        index: Position in the log (1-indexed, 0 is invalid)
        command: The state machine command (e.g., SQLite write operation)
        command_type: Type of command for routing (e.g., "insert_chunk", "delete_library")
    """

    term: int
    index: int
    command: Dict[str, Any]
    command_type: str


@dataclass
class RequestVoteRequest:
    """RequestVote RPC request sent by candidates during election.

    When a follower's election timeout expires, it transitions to candidate,
    increments its term, votes for itself, and sends RequestVote RPCs to all
    other nodes to gather votes.

    Attributes:
        term: Candidate's current term
        candidate_id: Candidate's node ID requesting vote
        last_log_index: Index of candidate's last log entry
        last_log_term: Term of candidate's last log entry
    """

    term: int
    candidate_id: str
    last_log_index: int
    last_log_term: int


@dataclass
class RequestVoteResponse:
    """RequestVote RPC response sent by nodes to candidates.

    A node grants its vote if:
    1. The candidate's term is at least as current as the receiver's term
    2. The receiver hasn't already voted in this term
    3. The candidate's log is at least as up-to-date as the receiver's log

    Attributes:
        term: Responder's current term (for candidate to update itself)
        vote_granted: True if candidate received vote, False otherwise
    """

    term: int
    vote_granted: bool


@dataclass
class AppendEntriesRequest:
    """AppendEntries RPC request sent by leader for log replication and heartbeat.

    The leader sends AppendEntries RPCs to followers to:
    1. Replicate log entries (when entries list is non-empty)
    2. Provide heartbeat to prevent elections (when entries list is empty)

    Attributes:
        term: Leader's current term
        leader_id: Leader's node ID (so followers can redirect clients)
        prev_log_index: Index of log entry immediately preceding new ones
        prev_log_term: Term of prev_log_index entry
        entries: Log entries to replicate (empty for heartbeat)
        leader_commit: Leader's commit index (to update follower's commit index)
    """

    term: int
    leader_id: str
    prev_log_index: int
    prev_log_term: int
    entries: List[LogEntry]
    leader_commit: int


@dataclass
class AppendEntriesResponse:
    """AppendEntries RPC response sent by followers to leader.

    A follower accepts entries if:
    1. The leader's term is at least as current as the follower's term
    2. The follower's log matches the leader's at prev_log_index/term

    Attributes:
        term: Responder's current term (for leader to update itself)
        success: True if follower's log matched and entries were appended
        match_index: Follower's last log index (for leader to update match_index)
    """

    term: int
    success: bool
    match_index: int = 0


@dataclass
class RaftPersistentState:
    """Persistent state that must survive crashes.

    These fields must be persisted to stable storage (SQLite) before
    responding to RPCs to ensure correctness after crashes.

    Attributes:
        current_term: Latest term server has seen (monotonically increasing)
        voted_for: CandidateId that received vote in current term (None if none)
        log: Log entries (list index = log index - 1, since log is 1-indexed)
    """

    current_term: int = 0
    voted_for: Optional[str] = None
    log: List[LogEntry] = field(default_factory=list)


@dataclass
class RaftVolatileState:
    """Volatile state on all servers (reset on restart).

    These fields are derived from the persistent state and can be
    reconstructed after a crash.

    Attributes:
        commit_index: Index of highest log entry known to be committed
        last_applied: Index of highest log entry applied to state machine
    """

    commit_index: int = 0
    last_applied: int = 0


@dataclass
class RaftLeaderState:
    """Volatile state on leaders only (reinitialized after election).

    Leaders track follower progress to determine when log entries are
    committed (replicated on a majority) and which entries to send.

    Attributes:
        next_index: For each server, index of next log entry to send
        match_index: For each server, index of highest log entry known to be replicated
    """

    next_index: Dict[str, int] = field(default_factory=dict)
    match_index: Dict[str, int] = field(default_factory=dict)
