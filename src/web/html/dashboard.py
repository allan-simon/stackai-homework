"""
HTML fragment endpoints for dashboard
Returns formatted HTML for HTMX consumption
"""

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
    - Cluster status (Raft)

    Returns formatted HTML for HTMX display.
    """
    client = get_vectordb_client()

    try:
        # Fetch libraries
        async with client:
            libraries = await client.list_libraries()

        total_libraries = len(libraries)
        total_documents = sum(lib.get("document_count", 0) for lib in libraries)

        # Fetch cluster status from app.state
        raft_node = getattr(request.app.state, "raft_node", None)

        if raft_node is None:
            # Single-node mode (Raft not configured)
            cluster_html = """
            <div class="bg-white rounded-lg shadow p-6">
                <h3 class="text-lg font-semibold text-gray-900 mb-4">Cluster Status</h3>
                <div class="text-center py-4">
                    <span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-gray-100 text-gray-800">
                        ⚙️ Single-node mode
                    </span>
                    <p class="text-xs text-gray-500 mt-2">Raft consensus not configured</p>
                </div>
            </div>
            """
        else:
            try:
                # Get status directly from Raft node
                cluster_state = (await raft_node.get_state()).value
                node_id = raft_node.node_id
                term = await raft_node.get_term()

                # Determine cluster health badge
                if cluster_state == "leader":
                    status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-green-100 text-green-800">🟢 Leader</span>'
                elif cluster_state == "follower":
                    status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-blue-100 text-blue-800">🔵 Follower</span>'
                elif cluster_state == "candidate":
                    status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-yellow-100 text-yellow-800">🟡 Candidate</span>'
                else:
                    status_badge = '<span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-gray-100 text-gray-800">⚪ Unknown</span>'

                cluster_html = f"""
                <div class="bg-white rounded-lg shadow p-6">
                    <h3 class="text-lg font-semibold text-gray-900 mb-4">Cluster Status</h3>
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
                    </div>
                </div>
                """
            except Exception:
                # If accessing Raft status fails, show error state
                cluster_html = """
                <div class="bg-white rounded-lg shadow p-6">
                    <h3 class="text-lg font-semibold text-gray-900 mb-4">Cluster Status</h3>
                    <div class="text-center py-4">
                        <span class="inline-flex items-center px-3 py-1 rounded-full text-sm font-medium bg-red-100 text-red-800">
                            ⚠️ Error
                        </span>
                        <p class="text-xs text-gray-500 mt-2">Could not fetch cluster status</p>
                    </div>
                </div>
                """

        # Build stats cards
        return f"""
        <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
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

            <!-- Cluster Status -->
            {cluster_html}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p>Error loading dashboard: {str(e)}</p>
        </x-error-state>
        """
