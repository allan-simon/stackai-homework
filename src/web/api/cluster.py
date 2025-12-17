"""
Cluster status API endpoints for web service.

Provides cluster information by querying the VectorDB backend via SDK.
"""

from typing import Any, cast

import httpx
from fastapi import APIRouter, HTTPException

from ..config import settings

router = APIRouter()


@router.get("/cluster/status")
async def get_cluster_status() -> dict[str, Any]:
    """
    Get Raft cluster status from the VectorDB backend.

    Queries the /raft/status endpoint on the configured VectorDB service.
    In cluster mode (multiple nodes), queries the first available node.

    Returns:
        Cluster status with node_id, state, term, leader_id, and is_leader

    Raises:
        HTTPException: If unable to query any node
    """
    # Parse node URLs from settings
    nodes = [url.strip() for url in settings.vectordb_url.split(",")]

    # Try each node until one succeeds
    last_error = None
    for node_url in nodes:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{node_url}/raft/status")
                response.raise_for_status()
                return cast(dict[str, Any], response.json())
        except Exception as e:
            last_error = e
            continue

    # All nodes failed
    raise HTTPException(status_code=503, detail=f"Unable to query cluster status: {last_error}")
