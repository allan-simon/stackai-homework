"""
Ingestion Service FastAPI Application

This module provides the ingestion service that handles document processing workflows.
It can be run standalone or mounted in the monolith application.

Deployment modes:
1. Standalone microservice: python -m ingestion.main
2. Mounted in monolith: imported by src.main and mounted at /ingest

The ingestion service is responsible for:
- Accepting ZIP file uploads
- Detecting content types (text, code, markdown)
- Applying adaptive chunking strategies
- Generating embeddings via Cohere API
- Indexing documents via VectorDB API
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..version import __version__
from .api.v1 import upload

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "module": "%(name)s", "message": "%(message)s"}',
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


def create_ingestion_app() -> FastAPI:
    """
    Factory function to create the Ingestion Service FastAPI application.

    This allows the app to be used in multiple deployment modes:
    - Standalone: Run this app directly (microservice mode)
    - Monolith: Mount this app in a parent FastAPI app at /ingest

    Returns:
        FastAPI: Configured Ingestion Service application
    """
    # Initialize FastAPI app
    app = FastAPI(
        title="Ingestion Service API",
        description="Document ingestion service with ZIP upload and Temporal workflows",
        version=__version__,
    )

    # CORS middleware (will inherit from parent in monolith mode, but keep for standalone)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # TODO: Configure from settings in production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include API routers
    app.include_router(upload.router, prefix="/api/v1")

    logger.info("Ingestion service initialized")

    return app


# Create the app instance (for backwards compatibility and direct execution)
app = create_ingestion_app()


# Entry point for standalone execution
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "ingestion.main:app",
        host="0.0.0.0",
        port=8001,  # Different port for standalone mode
        reload=True,
    )
