"""Raft consensus clustering module.

This module implements the Raft consensus algorithm for distributed
coordination in a leader-follower architecture.

Design Decisions:
    - Fixed 3-node cluster (no dynamic membership/joint consensus)
    - HTTP/REST for inter-node RPC communication
    - Python stdlib only (no external Raft libraries)
    - Replicates SQLite writes only (in-memory indexes derived from SQLite)

Architecture:
    - RaftNode: Core state machine (election, state transitions)
    - RaftConfig: Cluster configuration (static 3-node membership)
    - RaftState: Data structures (log entries, RPC messages)

Future Enhancements (not implemented):
    - Joint consensus for dynamic membership (autoscaling)
    - Log compaction with snapshots
    - Configuration changes (add/remove nodes)

References:
    - Raft Paper: https://raft.github.io/raft.pdf
"""

from vectordb.clustering.raft_config import (
    RaftClusterConfig,
    RaftNodeConfig,
    create_cluster_config_from_env,
)
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_rpc import RaftRPCClient
from vectordb.clustering.raft_state import (
    AppendEntriesRequest,
    AppendEntriesResponse,
    LogEntry,
    NodeState,
    RaftLeaderState,
    RaftPersistentState,
    RaftVolatileState,
    RequestVoteRequest,
    RequestVoteResponse,
)

__all__ = [
    # Node
    "RaftNode",
    # Config
    "RaftClusterConfig",
    "RaftNodeConfig",
    "create_cluster_config_from_env",
    # RPC
    "RaftRPCClient",
    # State
    "NodeState",
    "RaftPersistentState",
    "RaftVolatileState",
    "RaftLeaderState",
    "LogEntry",
    # RPC Messages
    "RequestVoteRequest",
    "RequestVoteResponse",
    "AppendEntriesRequest",
    "AppendEntriesResponse",
]
