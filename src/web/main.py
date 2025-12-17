"""
Web Frontend Service
Serves static files and HTML fragments for HTMX-based UI
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .version import __version__
from .html.health import router as health_router
from .html.libraries import router as libraries_router
from .html.upload import router as upload_router
from .html.documents import router as documents_router
from .html.dashboard import router as dashboard_router
from .api.cluster import router as cluster_router


def create_web_app() -> FastAPI:
    """
    Factory function to create the Web Frontend FastAPI application.

    This serves:
    - Static files (HTML, CSS, JS) at /static
    - HTML fragments for HTMX at /html
    - Root endpoint redirects to /static/index.html

    This allows the app to be used in multiple deployment modes:
    - Standalone: Run this app directly (microservice mode)
    - Monolith: Mount this app in a parent FastAPI app alongside other services

    Returns:
        FastAPI: Configured Web Frontend application
    """
    _app = FastAPI(
        title="Web Frontend",
        description="HTMX-based web interface for Vector Database",
        version=__version__,
    )

    # Include HTML fragment endpoints (for HTMX)
    _app.include_router(health_router, prefix="/html")
    _app.include_router(libraries_router, prefix="/html")
    _app.include_router(upload_router, prefix="/html")
    _app.include_router(documents_router, prefix="/html")
    _app.include_router(dashboard_router, prefix="/html")

    # Include API endpoints (JSON)
    _app.include_router(cluster_router, prefix="/api")

    # Mount static files
    project_root = Path(__file__).parent.parent.parent
    static_path = project_root / "static"
    if static_path.exists():
        _app.mount("/static", StaticFiles(directory=str(static_path), html=True), name="static")

    @_app.get("/")
    async def root() -> RedirectResponse:
        """Root endpoint - redirects to static frontend"""
        return RedirectResponse(url="/static/index.html")

    return _app


# Create the app instance (for standalone execution)
app = create_web_app()
