"""
Vector Database REST API
FastAPI application entry point
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .api.exception_handlers import (
    handle_invalid_index_type,
    handle_resource_already_exists,
    handle_resource_not_found,
    handle_validation_error,
)
from .api.v1 import chunks, documents, libraries
from .config import settings
from .domain.exceptions import (
    InvalidIndexTypeError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
)

# Setup structured logging
logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "module": "%(name)s", "message": "%(message)s"}',
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """Application lifespan manager"""
    logger.info("Starting Vector Database API")
    logger.info(f"Environment: {settings.environment}")
    logger.info(f"Debug mode: {settings.debug}")

    # Initialize database
    from .storage.database import initialize_database

    db = initialize_database(settings.database_path)
    await db.initialize()
    logger.info("Database initialized successfully")

    # Initialize IndexManager (application-scoped singleton)
    from .repositories.library import LibraryRepository
    from .services.index_manager import IndexManager

    library_repo = LibraryRepository(db)
    index_manager = IndexManager(library_repo)
    app.state.index_manager = index_manager
    logger.info("IndexManager initialized successfully")

    yield

    # Cleanup
    await db.close()
    logger.info("Shutting down Vector Database API")


# Initialize FastAPI app
app = FastAPI(
    title="Vector Database API",
    description="Production-ready Vector Database REST API with SQLite + custom indexing algorithms",
    version="0.1.0",
    lifespan=lifespan,
    debug=settings.debug,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register exception handlers
app.add_exception_handler(ResourceNotFoundError, handle_resource_not_found)  # type: ignore[arg-type]
app.add_exception_handler(ResourceAlreadyExistsError, handle_resource_already_exists)  # type: ignore[arg-type]
app.add_exception_handler(ValidationError, handle_validation_error)  # type: ignore[arg-type]
app.add_exception_handler(InvalidIndexTypeError, handle_invalid_index_type)  # type: ignore[arg-type]

# Include API routers
app.include_router(libraries.router, prefix="/api/v1")
app.include_router(documents.router, prefix="/api/v1")
app.include_router(chunks.router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "vectordb",
        "version": "0.1.0",
    }


@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "message": "Vector Database API",
        "docs": "/docs",
        "health": "/health",
        "metrics": "/metrics",
    }


@app.get("/metrics")
async def metrics():
    """
    Prometheus metrics endpoint for K8s monitoring.

    Exposes Prometheus metrics in text format for scraping by Prometheus server.
    Configure Prometheus to scrape this endpoint to collect lock statistics,
    wait times, timeout counts, and current lock holders.

    Example Prometheus config:
        - job_name: 'vectordb'
          kubernetes_sd_configs:
            - role: pod
          metrics_path: /metrics
          relabel_configs:
            - source_labels: [__meta_kubernetes_pod_label_app]
              action: keep
              regex: vectordb

    Returns:
        Prometheus metrics in text exposition format
    """
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/v1/stats/locks")
async def get_lock_stats():
    """
    Get in-memory lock statistics for debugging.

    Returns per-lock statistics from IndexManager's lock instances.
    Useful for debugging specific pod behavior, while Prometheus metrics
    provide aggregated monitoring across all pods.

    Returns:
        JSON dictionary with lock statistics per library:
        - read_acquisitions: Total successful read acquisitions
        - write_acquisitions: Total successful write acquisitions
        - read_timeouts: Total read acquisition timeouts
        - write_timeouts: Total write acquisition timeouts
        - avg_read_wait_time_seconds: Average read wait time
        - avg_write_wait_time_seconds: Average write wait time
        - lock_status: Current lock state (readers, writers, waiting_writers)

    Example:
        {
            "library_123": {
                "read_acquisitions": 1523,
                "write_acquisitions": 42,
                "avg_read_wait_time_seconds": 0.003,
                "lock_status": {"readers": 2, "writers": 0, "waiting_writers": 0}
            }
        }
    """
    # Get IndexManager from app state (may not be available in test scenarios)
    index_manager = getattr(app.state, "index_manager", None)

    # Collect stats from all locks in IndexManager
    # Note: IndexManager will need to expose lock statistics
    # For now, return basic structure showing the pattern
    lock_stats = {}

    if index_manager is None:
        return {
            "locks": lock_stats,
            "note": "IndexManager not initialized (app not fully started)",
        }

    # TODO: Once IndexManager uses RWLockWithStats, collect stats like:
    # for library_id, lock in index_manager.get_locks():
    #     lock_stats[library_id] = lock.get_stats()

    return {
        "locks": lock_stats,
        "note": "Lock statistics will be populated when IndexManager integrates RWLockWithStats",
    }
