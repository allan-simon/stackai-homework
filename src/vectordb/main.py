"""
Vector Database REST API
FastAPI application entry point
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
    }
