"""
HTML fragment endpoints for health checks
Returns formatted HTML for HTMX consumption
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from ...version import __version__

router = APIRouter()


@router.get("/health", response_class=HTMLResponse)
async def health_html() -> str:
    """
    Return health check as formatted HTML fragment.

    This endpoint is designed for HTMX - it returns an HTML fragment
    that can be swapped directly into the page, following the
    "Hypermedia as the Engine of Application State" (HATEOAS) principle.

    Returns:
        HTML fragment with health status
    """
    # In a real app, you might query actual health metrics here
    status_data = {
        "status": "healthy",
        "service": "vectordb",
        "version": __version__,
    }

    return f"""
    <x-health-success class="block text-left">
        <x-status-header class="block flex items-center justify-center mb-2 before:content-['✅'] before:text-2xl before:mr-2">
            <x-status-message class="font-semibold text-green-600">API Connected</x-status-message>
        </x-status-header>
        <pre class="text-xs bg-white p-3 rounded border border-gray-200 overflow-auto">{{\n  "status": "{status_data['status']}",\n  "service": "{status_data['service']}",\n  "version": "{status_data['version']}"\n}}</pre>
    </x-health-success>
    """
