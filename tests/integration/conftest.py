"""Shared fixtures for integration tests."""

import os
from pathlib import Path

# Set test API key BEFORE any imports that use config
os.environ.setdefault("COHERE_API_KEY", "test-api-key-for-integration-tests")

import pytest
from httpx import ASGITransport, AsyncClient

from vectordb.api import dependencies
from vectordb.main import app
from vectordb.repositories.library import LibraryRepository
from vectordb.services.index_manager import IndexManager
from vectordb.storage.database import initialize_database


@pytest.fixture
async def test_db(tmp_path: Path):
    """Create a temporary test database."""
    db_path = tmp_path / "test_integration.db"
    db = initialize_database(db_path)
    await db.initialize()
    yield db
    await db.close()


@pytest.fixture
def override_dependencies(test_db):
    """Override database and set up IndexManager in app.state.

    Sets up the test environment to mirror production:
    1. Override database to use test database
    2. Create IndexManager and store in app.state (like production does at startup)

    This ensures all integration tests use real production code path.
    """
    # Override database
    app.dependency_overrides[dependencies.get_db] = lambda: test_db

    # Set up IndexManager in app.state (mimics production startup)
    library_repo = LibraryRepository(test_db)
    app.state.index_manager = IndexManager(library_repo)

    yield

    # Cleanup
    app.dependency_overrides.clear()
    if hasattr(app.state, "index_manager"):
        delattr(app.state, "index_manager")


@pytest.fixture
async def client(test_db, override_dependencies):
    """Create async test client for black-box testing.

    Makes HTTP requests to the app without knowledge of internal
    implementation details.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
