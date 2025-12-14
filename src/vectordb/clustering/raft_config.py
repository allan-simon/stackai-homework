"""Raft cluster configuration.

This module defines configuration for the Raft consensus cluster.
For this implementation, we use a fixed 3-node cluster configuration.

Design Decision - Fixed Cluster Membership:
    This implementation uses a FIXED 3-node cluster (static membership).
    Nodes are configured at startup and cannot be added or removed dynamically.

    Why not dynamic membership (joint consensus)?
    - Joint consensus is complex (requires two-phase configuration changes)
    - Fixed membership is sufficient for this use case
    - Can be added later for autoscaling if needed
    - Simplifies implementation while maintaining core Raft guarantees

    See Raft paper Section 6 for dynamic membership details (not implemented).

Timeouts:
    - Election timeout: 150-300ms (randomized to prevent split votes)
    - Heartbeat interval: 50ms (< election timeout to maintain leadership)

    These are standard Raft timeout values that balance:
    - Fast leader election (low latency on failures)
    - Network stability (avoid unnecessary elections)
"""

import os
from dataclasses import dataclass
from typing import List


@dataclass
class RaftNodeConfig:
    """Configuration for a single Raft node.

    Attributes:
        node_id: Unique identifier for this node (e.g., "node-1", "node-2")
        host: Host address for this node (e.g., "localhost", "node-1.cluster.local")
        port: Port for Raft RPC communication (e.g., 9001, 9002, 9003)
    """

    node_id: str
    host: str
    port: int

    def get_url(self) -> str:
        """Get the full URL for this node's Raft RPC endpoint."""
        return f"http://{self.host}:{self.port}"


@dataclass
class RaftClusterConfig:
    """Configuration for the Raft cluster.

    Attributes:
        node_id: This node's ID (must match one entry in nodes list)
        nodes: List of all nodes in the cluster (including this node)
        election_timeout_min_ms: Minimum election timeout in milliseconds
        election_timeout_max_ms: Maximum election timeout in milliseconds
        heartbeat_interval_ms: Interval between leader heartbeats in milliseconds
    """

    node_id: str
    nodes: List[RaftNodeConfig]
    election_timeout_min_ms: int = 150
    election_timeout_max_ms: int = 300
    heartbeat_interval_ms: int = 50

    def get_peer_nodes(self) -> List[RaftNodeConfig]:
        """Get list of all peer nodes (excluding this node)."""
        return [node for node in self.nodes if node.node_id != self.node_id]

    def get_this_node(self) -> RaftNodeConfig:
        """Get configuration for this node."""
        for node in self.nodes:
            if node.node_id == self.node_id:
                return node
        raise ValueError(f"Node {self.node_id} not found in cluster configuration")

    @property
    def majority_size(self) -> int:
        """Get the majority size for this cluster (floor(n/2) + 1)."""
        return len(self.nodes) // 2 + 1


def create_cluster_config_from_env() -> RaftClusterConfig:
    """Create cluster configuration from environment variables.

    Environment Variables:
        RAFT_NODE_ID: This node's ID (required)
        RAFT_NODE_1_HOST: Host for node 1 (default: localhost)
        RAFT_NODE_1_PORT: Port for node 1 (default: 9001)
        RAFT_NODE_2_HOST: Host for node 2 (default: localhost)
        RAFT_NODE_2_PORT: Port for node 2 (default: 9002)
        RAFT_NODE_3_HOST: Host for node 3 (default: localhost)
        RAFT_NODE_3_PORT: Port for node 3 (default: 9003)
        RAFT_ELECTION_TIMEOUT_MIN_MS: Min election timeout (default: 150)
        RAFT_ELECTION_TIMEOUT_MAX_MS: Max election timeout (default: 300)
        RAFT_HEARTBEAT_INTERVAL_MS: Heartbeat interval (default: 50)

    Returns:
        RaftClusterConfig with all nodes configured

    Raises:
        ValueError: If RAFT_NODE_ID is not set
    """
    node_id = os.getenv("RAFT_NODE_ID")
    if not node_id:
        raise ValueError("RAFT_NODE_ID environment variable is required")

    # Fixed 3-node cluster configuration
    nodes = [
        RaftNodeConfig(
            node_id="node-1",
            host=os.getenv("RAFT_NODE_1_HOST", "localhost"),
            port=int(os.getenv("RAFT_NODE_1_PORT", "9001")),
        ),
        RaftNodeConfig(
            node_id="node-2",
            host=os.getenv("RAFT_NODE_2_HOST", "localhost"),
            port=int(os.getenv("RAFT_NODE_2_PORT", "9002")),
        ),
        RaftNodeConfig(
            node_id="node-3",
            host=os.getenv("RAFT_NODE_3_HOST", "localhost"),
            port=int(os.getenv("RAFT_NODE_3_PORT", "9003")),
        ),
    ]

    return RaftClusterConfig(
        node_id=node_id,
        nodes=nodes,
        election_timeout_min_ms=int(os.getenv("RAFT_ELECTION_TIMEOUT_MIN_MS", "150")),
        election_timeout_max_ms=int(os.getenv("RAFT_ELECTION_TIMEOUT_MAX_MS", "300")),
        heartbeat_interval_ms=int(os.getenv("RAFT_HEARTBEAT_INTERVAL_MS", "50")),
    )
