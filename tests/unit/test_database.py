"""Unit tests for database initialization and schema."""

import pytest
from pathlib import Path
from vectordb.storage import Database
from vectordb.storage.migrations import MIGRATIONS


@pytest.fixture
async def temp_db(tmp_path: Path) -> Database:
    """Create a temporary database for testing.

    Args:
        tmp_path: pytest temporary directory fixture

    Returns:
        Database instance with temporary file
    """
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    await db.initialize()
    return db


async def test_database_initialization(temp_db: Database):
    """Test that database initializes correctly."""
    assert temp_db._initialized is True
    assert temp_db.db_path.exists()


async def test_schema_tables_created(temp_db: Database):
    """Test that all required tables are created."""
    async with temp_db.connection() as conn:
        # Check metadata table
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='_schema_metadata'"
        )
        assert await cursor.fetchone() is not None

        # Check libraries table
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='libraries'"
        )
        assert await cursor.fetchone() is not None

        # Check documents table
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='documents'"
        )
        assert await cursor.fetchone() is not None

        # Check chunks table
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='chunks'"
        )
        assert await cursor.fetchone() is not None


async def test_schema_version_stored(temp_db: Database):
    """Test that schema version timestamp is correctly stored."""
    async with temp_db.connection() as conn:
        cursor = await conn.execute("SELECT value FROM _schema_metadata WHERE key='schema_version'")
        row = await cursor.fetchone()
        assert row is not None
        # Should be the latest migration timestamp
        latest_timestamp = list(MIGRATIONS.keys())[-1]
        assert row[0] == latest_timestamp


async def test_foreign_keys_enabled(temp_db: Database):
    """Test that foreign key constraints are enabled."""
    async with temp_db.connection() as conn:
        cursor = await conn.execute("PRAGMA foreign_keys")
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == 1  # 1 means enabled


async def test_indexes_created(temp_db: Database):
    """Test that performance indexes are created."""
    async with temp_db.connection() as conn:
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_documents_library_id'"
        )
        assert await cursor.fetchone() is not None

        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_chunks_document_id'"
        )
        assert await cursor.fetchone() is not None


async def test_database_reset(temp_db: Database):
    """Test that database can be reset."""
    # Add some data
    async with temp_db.connection() as conn:
        await conn.execute(
            "INSERT INTO _schema_metadata (key, value) VALUES (?, ?)",
            ("test_key", "test_value"),
        )
        await conn.commit()

    # Reset database
    await temp_db.reset()

    # Verify data is gone but schema exists
    async with temp_db.connection() as conn:
        cursor = await conn.execute("SELECT value FROM _schema_metadata WHERE key='test_key'")
        assert await cursor.fetchone() is None

        # But schema version timestamp should be set
        cursor = await conn.execute("SELECT value FROM _schema_metadata WHERE key='schema_version'")
        row = await cursor.fetchone()
        assert row is not None
        latest_timestamp = list(MIGRATIONS.keys())[-1]
        assert row[0] == latest_timestamp


async def test_multiple_connections(temp_db: Database):
    """Test that multiple connections can be opened."""
    async with temp_db.connection() as conn1:
        async with temp_db.connection() as conn2:
            # Both connections should work
            cursor1 = await conn1.execute("SELECT 1")
            result1 = await cursor1.fetchone()
            assert result1[0] == 1

            cursor2 = await conn2.execute("SELECT 2")
            result2 = await cursor2.fetchone()
            assert result2[0] == 2
