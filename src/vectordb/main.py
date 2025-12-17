"""
Vector Database REST API
FastAPI application entry point
"""

import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import fastapi
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .version import __version__

from .api.exception_handlers import (
    handle_invalid_index_type,
    handle_not_leader_error,
    handle_resource_already_exists,
    handle_resource_not_found,
    handle_validation_error,
)
from .api.raft_endpoints import router as raft_router
from .api.v1 import chunks, documents, libraries, rag
from .config import settings
from .domain.exceptions import (
    InvalidIndexTypeError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
)

# Setup structured logging with DEBUG level to see asyncio internals
logging.basicConfig(
    level=logging.DEBUG,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "module": "%(name)s", "message": "%(message)s"}',
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager.

    Handles startup and shutdown:
    1. Initialize database
    2. Create IndexManager and store in app.state
    3. Run index recovery (rebuild indexes from SQLite)
    4. Mark system as ready
    """
    # Configure asyncio debug mode with lower threshold for slow callbacks
    import asyncio

    loop = asyncio.get_running_loop()
    loop.set_debug(True)
    loop.slow_callback_duration = 0.01  # 10ms threshold to catch more slow operations

    logger.info("Starting Vector Database API")
    logger.info(f"Environment: {settings.environment}")
    logger.info(f"Debug mode: {settings.debug}")
    logger.info("Asyncio debug mode enabled with 10ms slow callback threshold")

    # Initialize database
    from .storage.database import initialize_database

    db = initialize_database(settings.database_path)
    await db.initialize()
    logger.info("Database initialized successfully")

    # Initialize repositories
    from .repositories.chunk import ChunkRepository
    from .repositories.document import DocumentRepository
    from .repositories.idempotency import IdempotencyRepository
    from .repositories.library import LibraryRepository

    library_repo = LibraryRepository(db)
    document_repo = DocumentRepository(db)
    chunk_repo = ChunkRepository(db)
    idempotency_repo = IdempotencyRepository(db)

    # Initialize IndexManager (application-scoped singleton)
    from .services.index_manager import IndexManager

    index_manager = IndexManager(library_repo)
    app.state.index_manager = index_manager
    logger.info("IndexManager initialized successfully")

    # Run index recovery (rebuild from SQLite)
    from .services.index_recovery import IndexRecoveryService

    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)
    logger.info("Starting index recovery from SQLite...")

    try:
        recovery_stats = await recovery_service.recover_all_indexes()
        logger.info(
            f"Index recovery complete: "
            f"{recovery_stats['total_libraries']} libraries, "
            f"{recovery_stats['total_vectors']} vectors, "
            f"{recovery_stats['duration_seconds']}s"
        )

        # Mark system as ready
        index_manager.mark_ready()
        logger.info("System ready to serve traffic")
    except Exception as e:
        logger.error(f"Index recovery failed: {e}", exc_info=True)
        # Mark as ready anyway to allow API to start (indexes will be empty)
        index_manager.mark_ready()
        logger.warning("System started with empty indexes due to recovery failure")

    # Initialize Raft if configured
    raft_node = None
    write_coordinator = None

    if settings.raft_node_id:
        try:
            logger.info("Raft node ID configured, initializing Raft consensus...")
            from .clustering import RaftNode, create_cluster_config_from_env
            from .clustering.raft_state_machine import RaftStateMachine
            from .clustering.raft_write_coordinator import RaftWriteCoordinator
            from .repositories.raft_persistence import RaftPersistenceRepository

            # Create Raft configuration
            raft_config = create_cluster_config_from_env()

            # Create Raft persistence repository for durable log storage
            raft_persistence_repo = RaftPersistenceRepository(db, raft_config.node_id)
            logger.info(
                f"RaftPersistenceRepository initialized for node {raft_config.node_id} "
                f"(database: {settings.database_path})"
            )

            # Create Raft node with persistence
            raft_node = RaftNode(raft_config, raft_persistence_repo)

            # Create and wire up state machine with IndexManager for index updates
            state_machine = RaftStateMachine(
                chunk_repo=chunk_repo,
                document_repo=document_repo,
                library_repo=library_repo,
                idempotency_repo=idempotency_repo,
                index_manager=index_manager,
            )
            raft_node.set_state_machine_callback(state_machine.apply_log_entry)
            logger.info("RaftStateMachine callback registered with IndexManager")

            # Start Raft node
            await raft_node.start()

            # Create write coordinator for routing writes through Raft
            write_coordinator = RaftWriteCoordinator(raft_node=raft_node)
            logger.info("RaftWriteCoordinator initialized")

            # Store Raft components in app.state (FastAPI best practice)
            app.state.raft_node = raft_node
            app.state.write_coordinator = write_coordinator

            logger.info(
                f"Raft node {raft_node.node_id} started with distributed write coordination "
                f"({len(raft_config.nodes)}-node cluster)"
            )
        except Exception as e:
            logger.error(f"Failed to initialize Raft: {e}", exc_info=True)
            logger.warning("Continuing without Raft consensus")
    else:
        logger.info("Raft not configured (RAFT_NODE_ID not set), running in single-node mode")

    # Initialize Temporal client
    from temporalio.client import Client

    logger.info(f"Connecting to Temporal server at {settings.temporal_host}")

    try:
        temporal_client = await Client.connect(settings.temporal_host)
        app.state.temporal_client = temporal_client
        logger.info("Temporal client initialized successfully")
    except Exception as e:
        logger.error(f"Failed to connect to Temporal server: {e}", exc_info=True)
        logger.warning("RAG endpoint will not be available without Temporal connection")
        # Set to None so dependency injection can handle the error
        app.state.temporal_client = None

    yield

    # Cleanup Raft on shutdown
    if raft_node is not None:
        logger.info("Stopping Raft node...")
        await raft_node.stop()
        logger.info("Raft node stopped")

    # Cleanup
    await db.close()
    logger.info("Shutting down Vector Database API")


def create_vectordb_app() -> FastAPI:
    """
    Factory function to create the Vector Database FastAPI application.

    This allows the app to be used in multiple deployment modes:
    - Standalone: Run this app directly (microservice mode)
    - Monolith: Mount this app in a parent FastAPI app alongside other services

    Returns:
        FastAPI: Configured Vector Database application
    """
    # Initialize FastAPI app
    _app = FastAPI(
        title="Vector Database API",
        description="Production-ready Vector Database REST API with SQLite + custom indexing algorithms",
        version=__version__,
        lifespan=lifespan,
        debug=settings.debug,
    )

    # CORS middleware
    _app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register exception handlers
    _app.add_exception_handler(ResourceNotFoundError, handle_resource_not_found)  # type: ignore[arg-type]
    _app.add_exception_handler(ResourceAlreadyExistsError, handle_resource_already_exists)  # type: ignore[arg-type]
    _app.add_exception_handler(ValidationError, handle_validation_error)  # type: ignore[arg-type]
    _app.add_exception_handler(InvalidIndexTypeError, handle_invalid_index_type)  # type: ignore[arg-type]

    # Raft-specific exception handlers
    from .domain.exceptions import NotLeaderError

    _app.add_exception_handler(NotLeaderError, handle_not_leader_error)  # type: ignore[arg-type]

    # Include API routers
    _app.include_router(libraries.router, prefix="/api/v1")
    _app.include_router(documents.router, prefix="/api/v1")
    _app.include_router(chunks.router, prefix="/api/v1")
    _app.include_router(rag.router, prefix="/api/v1")
    _app.include_router(raft_router)  # Raft RPC endpoints

    # Define health/monitoring endpoints on _app (INSIDE factory function)
    @_app.get("/health")
    async def health_check() -> dict[str, str]:
        """Health check endpoint (liveness probe).

        Returns 200 as long as the process is running.
        """
        return {
            "status": "healthy",
            "service": "vectordb",
            "version": __version__,
        }

    @_app.get("/ready", response_model=None)
    async def readiness_check(request: fastapi.Request) -> JSONResponse | dict[str, str]:
        """Readiness check endpoint (readiness probe).

        Returns 200 when the system is ready to serve traffic (indexes loaded).
        Returns 503 during warm-up period (index recovery in progress).

        Kubernetes should use this endpoint for readiness probes.
        """
        from fastapi import status as http_status
        from fastapi.responses import JSONResponse

        # Get index manager from app state
        index_manager = request.app.state.index_manager

        if index_manager.is_warming_up():
            return JSONResponse(
                status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "warming_up",
                    "message": "System is recovering indexes from disk, please wait...",
                },
            )

        return {
            "status": "ready",
            "service": "vectordb",
            "version": __version__,
        }

    @_app.get("/")
    async def root() -> dict[str, str]:
        """Root endpoint"""
        return {
            "message": "Vector Database API",
            "docs": "/docs",
            "health": "/health",
            "ready": "/ready",
            "metrics": "/metrics",
        }

    @_app.get("/metrics")
    async def metrics() -> Response:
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

    @_app.get("/api/v1/stats/locks")
    async def get_lock_stats(request: fastapi.Request) -> dict[str, Any]:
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
        index_manager = getattr(request.app.state, "index_manager", None)

        if index_manager is None:
            return {
                "locks": {},
                "note": "IndexManager not initialized (app not fully started)",
            }

        # Collect stats from all cached indexes
        lock_stats: dict[str, dict[str, Any]] = {}
        cached_library_ids = index_manager.get_cached_libraries()

        for library_id in cached_library_ids:
            index_info = index_manager.get_index_info(library_id)
            if index_info:
                lock_stats[library_id] = {
                    "size": index_info["size"],
                    "dimension": index_info["dimension"],
                    "lock_status": index_info["lock_status"],
                }

        return {
            "locks": lock_stats,
            "total_cached_libraries": len(cached_library_ids),
        }

    return _app


# Create the app instance (for backwards compatibility with tests and direct execution)
app = create_vectordb_app()
