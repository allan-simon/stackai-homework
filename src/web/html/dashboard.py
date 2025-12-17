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

    Fetches Raft cluster status from VectorDB backend.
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
            raft_status = cluster_response.json()
            cluster_state = raft_status.get("state", "unknown")
            node_id = raft_status.get("node_id", "unknown")
            term = raft_status.get("term", 0)
            leader_id = raft_status.get("leader_id")

            # Determine cluster health badge
            if cluster_state == "leader":
                status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-green-100 text-green-800">🟢 Leader</span>'
            elif cluster_state == "follower":
                status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-blue-100 text-blue-800">🔵 Follower</span>'
            elif cluster_state == "candidate":
                status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-yellow-100 text-yellow-800">🟡 Candidate</span>'
            else:
                status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-gray-100 text-gray-800">⚪ Unknown</span>'

            leader_html = ""
            if leader_id:
                leader_html = f"""
                <div class="flex items-center justify-between">
                    <span class="text-sm text-gray-600">Leader ID</span>
                    <span class="text-sm font-mono text-gray-900">{leader_id}</span>
                </div>
                """

            return f"""
            <div class="space-y-3">
                <div class="flex items-center justify-between">
                    <span class="text-sm text-gray-600">Node State</span>
                    {status_badge}
                </div>
                <div class="flex items-center justify-between">
                    <span class="text-sm text-gray-600">Node ID</span>
                    <span class="text-sm font-mono text-gray-900">{node_id}</span>
                </div>
                <div class="flex items-center justify-between">
                    <span class="text-sm text-gray-600">Term</span>
                    <span class="text-sm font-semibold text-gray-900">{term}</span>
                </div>
                {leader_html}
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
