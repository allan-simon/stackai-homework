"""
HTML fragment endpoints for dashboard
Returns formatted HTML for HTMX consumption
"""

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ..client import get_vectordb_client

router = APIRouter()


@router.get("/dashboard/stats", response_class=HTMLResponse)
async def dashboard_stats_html(request: Request) -> str:
    """
    Return dashboard statistics as HTML fragment.

    Fetches:
    - Total libraries count
    - Total documents count

    Returns formatted HTML for HTMX display.
    """
    client = get_vectordb_client()

    try:
        # Fetch libraries
        async with client:
            libraries = await client.list_libraries()

        total_libraries = len(libraries)
        total_documents = sum(lib.get("document_count", 0) for lib in libraries)

        # Build stats cards (without cluster status)
        return f"""
        <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
            <!-- Total Libraries -->
            <div class="bg-white rounded-lg shadow p-6">
                <div class="flex items-center justify-between">
                    <div>
                        <p class="text-sm font-medium text-gray-600">Total Libraries</p>
                        <p class="text-3xl font-bold text-gray-900 mt-2">{total_libraries}</p>
                    </div>
                    <div class="text-4xl">🗂️</div>
                </div>
            </div>

            <!-- Total Documents -->
            <div class="bg-white rounded-lg shadow p-6">
                <div class="flex items-center justify-between">
                    <div>
                        <p class="text-sm font-medium text-gray-600">Total Documents</p>
                        <p class="text-3xl font-bold text-gray-900 mt-2">{total_documents}</p>
                    </div>
                    <div class="text-4xl">📄</div>
                </div>
            </div>
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p>Error loading dashboard: {str(e)}</p>
        </x-error-state>
        """


@router.get("/dashboard/cluster-status", response_class=HTMLResponse)
async def cluster_status_html(request: Request) -> str:
    """
    Return cluster status as HTML fragment.

    Fetches Raft cluster status from all VectorDB nodes.
    Refreshes independently from other dashboard stats.

    Returns formatted HTML for HTMX display.
    """
    try:
        async with httpx.AsyncClient() as http_client:
            # Call the web service's cluster status API
            base_url = str(request.base_url).rstrip("/")
            cluster_response = await http_client.get(
                f"{base_url}/web/api/cluster/status", timeout=5.0
            )
            cluster_response.raise_for_status()
            cluster_data = cluster_response.json()

            nodes = cluster_data.get("nodes", [])
            cluster_healthy = cluster_data.get("cluster_healthy", False)
            online_nodes = cluster_data.get("online_nodes", 0)
            total_nodes = cluster_data.get("total_nodes", 0)

            # Overall cluster health badge
            if cluster_healthy:
                health_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-green-100 text-green-800">✓ Healthy</span>'
            else:
                health_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-red-100 text-red-800">⚠ Degraded</span>'

            # Build nodes list
            nodes_html = ""
            for node in nodes:
                node_id = node.get("node_id", "unknown")
                status = node.get("status")

                if status == "online":
                    state = node.get("state", "unknown")
                    is_leader = node.get("is_leader", False)
                    term = node.get("term", 0)
                    leader_id = node.get("leader_id")

                    # State badge
                    if state == "leader":
                        state_badge = '<span class="inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-green-100 text-green-800">🟢 Leader</span>'
                    elif state == "follower":
                        state_badge = '<span class="inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-blue-100 text-blue-800">🔵 Follower</span>'
                    elif state == "candidate":
                        state_badge = '<span class="inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-yellow-100 text-yellow-800">🟡 Candidate</span>'
                    else:
                        state_badge = '<span class="inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-gray-100 text-gray-800">⚪ Unknown</span>'

                    # Leader info
                    leader_info = ""
                    if leader_id:
                        leader_info = f'<span class="text-xs text-gray-500">→ {leader_id}</span>'

                    nodes_html += f"""
                    <div class="py-2 border-b border-gray-100 last:border-b-0">
                        <div class="flex items-center justify-between mb-1">
                            <div class="flex items-center space-x-3">
                                <span class="text-sm font-mono text-gray-900">{node_id}</span>
                                {state_badge}
                            </div>
                            <span class="text-xs text-gray-500">term {term}</span>
                        </div>
                        {f'<div class="text-xs text-gray-500 ml-0">Leader: {leader_info}</div>' if leader_id else ''}
                    </div>
                    """
                else:
                    # Offline node
                    nodes_html += f"""
                    <div class="flex items-center justify-between py-2 border-b border-gray-100 last:border-b-0">
                        <div class="flex items-center space-x-3">
                            <span class="text-sm font-mono text-gray-400">{node_id}</span>
                            <span class="inline-flex items-center px-2 py-1 rounded text-xs font-medium bg-gray-100 text-gray-600">⚫ Offline</span>
                        </div>
                        <span class="text-xs text-gray-400">unreachable</span>
                    </div>
                    """

            return f"""
            <div class="space-y-4">
                <div class="flex items-center justify-between pb-3 border-b border-gray-200">
                    <div class="flex items-center space-x-2">
                        <span class="text-sm text-gray-600">Cluster Health</span>
                        {health_badge}
                    </div>
                    <span class="text-xs text-gray-500">{online_nodes}/{total_nodes} nodes online</span>
                </div>
                <div class="space-y-1">
                    {nodes_html}
                </div>
            </div>
            """
    except Exception as e:
        # If cluster status fails, show degraded state
        return f"""
        <div class="text-center py-4">
            <span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-red-100 text-red-800">
                ⚠️ Unavailable
            </span>
            <p class="text-xs text-gray-500 mt-2">Could not fetch cluster status</p>
            <p class="text-xs text-gray-400 mt-1">{str(e)}</p>
        </div>
        """
