"""
Cluster status API endpoints for web service.

Provides cluster information by querying the VectorDB backend via SDK.
"""

from typing import Any

import httpx
from fastapi import APIRouter

from ..config import settings

router = APIRouter()


@router.get("/cluster/status")
async def get_cluster_status() -> dict[str, Any]:
    """
    Get Raft cluster status from all nodes in the VectorDB backend.

    Queries the /raft/status endpoint on all configured VectorDB nodes.
    Returns status for each node, including offline nodes.

    Returns:
        Dictionary with:
        - nodes: List of node statuses (one per node)
        - cluster_healthy: Boolean indicating if majority is online
        - total_nodes: Total number of configured nodes
        - online_nodes: Number of reachable nodes
    """
    # Parse node URLs from settings
    node_urls = [url.strip() for url in settings.vectordb_url.split(",")]

    nodes_status = []
    online_count = 0

    # Query each node individually
    async with httpx.AsyncClient(timeout=2.0) as client:
        for node_url in node_urls:
            try:
                response = await client.get(f"{node_url}/raft/status")
                response.raise_for_status()
                node_data = response.json()
                nodes_status.append(
                    {
                        "url": node_url,
                        "status": "online",
                        "node_id": node_data.get("node_id"),
                        "state": node_data.get("state"),
                        "term": node_data.get("term"),
                        "leader_id": node_data.get("leader_id"),
                        "is_leader": node_data.get("is_leader", False),
                    }
                )
                online_count += 1
            except Exception as e:
                # Node is offline or unreachable
                nodes_status.append(
                    {
                        "url": node_url,
                        "status": "offline",
                        "error": str(e),
                    }
                )

    total_nodes = len(node_urls)
    majority = (total_nodes // 2) + 1
    cluster_healthy = online_count >= majority

    return {
        "nodes": nodes_status,
        "total_nodes": total_nodes,
        "online_nodes": online_count,
        "cluster_healthy": cluster_healthy,
        "majority_required": majority,
    }
