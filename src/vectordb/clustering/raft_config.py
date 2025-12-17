"""Raft cluster configuration.

This module defines configuration for the Raft consensus cluster.
Supports N-node clusters with static membership (configured at startup).

Design Decision - Fixed Cluster Membership:
    This implementation uses STATIC cluster membership (typically 3-5 nodes).
    Nodes are configured at startup via Pydantic Settings (raft_peers/raft_nodes) and
    cannot be added or removed dynamically during runtime.

    Configuration Format:
        RAFT_PEERS="node-1=localhost:9001,node-2=localhost:9002,node-3=localhost:9003"
        (Legacy: RAFT_NODES="node-1@localhost:9001,node-2@localhost:9002,node-3@localhost:9003")

    Supports N nodes (odd numbers recommended: 3, 5, 7 for optimal fault tolerance).

    Why not dynamic membership (joint consensus)?
    - Joint consensus is complex (requires two-phase configuration changes)
    - Fixed membership is sufficient for most use cases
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

from dataclasses import dataclass
from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from ..config import Settings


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


def create_cluster_config_from_env(settings: "Settings | None" = None) -> RaftClusterConfig:
    """Create cluster configuration from Pydantic Settings.

    Uses Pydantic BaseSettings for configuration (consistent with rest of codebase).
    Supports both RAFT_PEERS (Kubernetes format) and RAFT_NODES (legacy format).

    Args:
        settings: Optional Settings instance. If None, imports and uses global settings.

    Configuration (via Pydantic Settings):
        raft_node_id: This node's ID (required, must match one node in raft_peers/raft_nodes)
        raft_peers: Comma-separated list of nodes in format "node-id=host:port" (preferred)
                    Example: "node-1=localhost:9001,node-2=localhost:9002,node-3=localhost:9003"
        raft_nodes: Legacy format "node-id@host:port"
                    Example: "node-1@localhost:9001,node-2@localhost:9002,node-3@localhost:9003"
                    Default: 3-node localhost cluster (ports 9001, 9002, 9003)
        raft_election_timeout_min_ms: Min election timeout (default: 150)
        raft_election_timeout_max_ms: Max election timeout (default: 300)
        raft_heartbeat_interval_ms: Heartbeat interval (default: 50)

    Returns:
        RaftClusterConfig with all nodes configured

    Raises:
        ValueError: If raft_node_id is not set or not found in raft_peers/raft_nodes
        ValueError: If raft_peers/raft_nodes format is invalid
    """
    # Import settings if not provided (avoid circular import)
    if settings is None:
        from ..config import settings as _settings

        settings = _settings

    node_id = settings.raft_node_id
    if not node_id:
        raise ValueError("raft_node_id is required (set RAFT_NODE_ID environment variable)")

    # Use raft_peers (preferred) or raft_nodes (legacy)
    nodes_str = settings.raft_peers or settings.raft_nodes

    # Parse node specifications
    nodes = []
    for node_spec in nodes_str.split(","):
        node_spec = node_spec.strip()
        if not node_spec:
            continue

        try:
            # Support both formats:
            # - RAFT_PEERS: node-id=host:port
            # - RAFT_NODES: node-id@host:port (legacy)
            if "=" in node_spec:
                # RAFT_PEERS format
                node_part, address_part = node_spec.split("=", 1)
            elif "@" in node_spec:
                # RAFT_NODES format (legacy)
                node_part, address_part = node_spec.split("@", 1)
            else:
                raise ValueError("Missing separator (= or @)")

            host, port_str = address_part.rsplit(":", 1)
            port = int(port_str)

            nodes.append(RaftNodeConfig(node_id=node_part, host=host, port=port))
        except (ValueError, AttributeError) as e:
            raise ValueError(
                f"Invalid node format: '{node_spec}'. "
                f"Expected format: 'node-id=host:port' or 'node-id@host:port'. Error: {e}"
            ) from e

    if not nodes:
        raise ValueError("RAFT_NODES must contain at least one node")

    # Verify this node's ID exists in the cluster
    node_ids = {node.node_id for node in nodes}
    if node_id not in node_ids:
        raise ValueError(
            f"raft_node_id '{node_id}' not found in cluster configuration. "
            f"Available nodes: {', '.join(node_ids)}"
        )

    return RaftClusterConfig(
        node_id=node_id,
        nodes=nodes,
        election_timeout_min_ms=settings.raft_election_timeout_min_ms,
        election_timeout_max_ms=settings.raft_election_timeout_max_ms,
        heartbeat_interval_ms=settings.raft_heartbeat_interval_ms,
    )
