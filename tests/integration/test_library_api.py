"""Integration tests for Library API endpoints."""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from vectordb.main import app
from vectordb.storage.database import initialize_database


@pytest.fixture
async def test_db(tmp_path: Path):
    """Create a temporary test database."""
    db_path = tmp_path / "test.db"
    db = initialize_database(db_path)
    await db.initialize()
    yield db
    await db.close()


@pytest.fixture
async def client(test_db):
    """Create async test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


class TestLibraryAPI:
    """Test suite for Library API endpoints."""

    async def test_create_library_success(self, client):
        """Test successful library creation."""
        # Arrange
        library_data = {
            "name": "test-library",
            "description": "Test library description",
            "vector_dimension": 768,
            "index_type": "flat",
            "index_config": {},
            "metadata": {"test": "value"},
        }

        # Act
        response = await client.post("/api/v1/libraries", json=library_data)

        # Assert
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "test-library"
        assert data["description"] == "Test library description"
        assert data["vector_dimension"] == 768
        assert data["index_type"] == "flat"
        assert data["document_count"] == 0
        assert data["chunk_count"] == 0
        assert "library_id" in data
        assert "created_at" in data

    async def test_create_library_duplicate_name(self, client):
        """Test that creating library with duplicate name returns 409."""
        # Arrange
        library_data = {
            "name": "duplicate-test",
            "description": "Test library",
            "vector_dimension": 768,
        }

        # Create first library
        response1 = await client.post("/api/v1/libraries", json=library_data)
        assert response1.status_code == 201

        # Act - try to create duplicate
        response2 = await client.post("/api/v1/libraries", json=library_data)

        # Assert
        assert response2.status_code == 409
        data = response2.json()
        assert data["detail"]["error"] == "resource_already_exists"
        assert data["detail"]["resource_type"] == "Library"
        assert data["detail"]["identifier"] == "duplicate-test"

    async def test_create_library_invalid_index_type(self, client):
        """Test that invalid index type returns 422 (Pydantic validation error)."""
        # Arrange
        library_data = {
            "name": "test-library",
            "description": "Test library",
            "vector_dimension": 768,
            "index_type": "invalid_type",
        }

        # Act
        response = await client.post("/api/v1/libraries", json=library_data)

        # Assert
        # FastAPI returns 422 for Pydantic validation errors
        assert response.status_code == 422
        data = response.json()
        assert "detail" in data
        # Verify the error is about index_type pattern mismatch
        assert any(error["loc"] == ["body", "index_type"] for error in data["detail"])

    async def test_list_libraries_empty(self, client):
        """Test listing libraries when none exist."""
        # Act
        response = await client.get("/api/v1/libraries")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 0

    async def test_list_libraries_with_data(self, client):
        """Test listing libraries with data."""
        # Arrange - create two libraries
        library1 = {
            "name": "library-1",
            "description": "First library",
            "vector_dimension": 768,
        }
        library2 = {
            "name": "library-2",
            "description": "Second library",
            "vector_dimension": 384,
            "index_type": "hnsw",
        }

        await client.post("/api/v1/libraries", json=library1)
        await client.post("/api/v1/libraries", json=library2)

        # Act
        response = await client.get("/api/v1/libraries")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2
        # Libraries should be ordered by created_at DESC (newest first)
        assert data[0]["name"] == "library-2"
        assert data[1]["name"] == "library-1"

    async def test_get_library_success(self, client):
        """Test getting a library by ID."""
        # Arrange - create a library
        library_data = {
            "name": "test-library",
            "description": "Test library",
            "vector_dimension": 768,
        }
        create_response = await client.post("/api/v1/libraries", json=library_data)
        created = create_response.json()
        library_id = created["library_id"]

        # Act
        response = await client.get(f"/api/v1/libraries/{library_id}")

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["library_id"] == library_id
        assert data["name"] == "test-library"

    async def test_get_library_not_found(self, client):
        """Test getting non-existent library returns 404."""
        # Act
        response = await client.get("/api/v1/libraries/non-existent-id")

        # Assert
        assert response.status_code == 404
        data = response.json()
        assert data["detail"]["error"] == "resource_not_found"
        assert data["detail"]["resource_type"] == "Library"
        assert data["detail"]["resource_id"] == "non-existent-id"

    async def test_update_library_success(self, client):
        """Test updating a library."""
        # Arrange - create a library
        library_data = {
            "name": "original-name",
            "description": "Original description",
            "vector_dimension": 768,
        }
        create_response = await client.post("/api/v1/libraries", json=library_data)
        created = create_response.json()
        library_id = created["library_id"]

        # Act - update the library
        update_data = {
            "name": "updated-name",
            "description": "Updated description",
            "metadata": {"updated": True},
        }
        response = await client.put(f"/api/v1/libraries/{library_id}", json=update_data)

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["library_id"] == library_id
        assert data["name"] == "updated-name"
        assert data["description"] == "Updated description"
        assert data["metadata"]["updated"] is True
        # Vector dimension should not change
        assert data["vector_dimension"] == 768

    async def test_update_library_not_found(self, client):
        """Test updating non-existent library returns 404."""
        # Act
        update_data = {"name": "updated-name"}
        response = await client.put("/api/v1/libraries/non-existent-id", json=update_data)

        # Assert
        assert response.status_code == 404
        data = response.json()
        assert data["detail"]["error"] == "resource_not_found"

    async def test_update_library_name_conflict(self, client):
        """Test updating library to existing name returns 409."""
        # Arrange - create two libraries
        library1 = {"name": "library-1", "description": "First", "vector_dimension": 768}
        library2 = {"name": "library-2", "description": "Second", "vector_dimension": 768}

        await client.post("/api/v1/libraries", json=library1)
        response2 = await client.post("/api/v1/libraries", json=library2)

        library2_id = response2.json()["library_id"]

        # Act - try to rename library-2 to library-1
        update_data = {"name": "library-1"}
        response = await client.put(f"/api/v1/libraries/{library2_id}", json=update_data)

        # Assert
        assert response.status_code == 409
        data = response.json()
        assert data["detail"]["error"] == "resource_already_exists"
        assert data["detail"]["identifier"] == "library-1"

    async def test_delete_library_success(self, client):
        """Test deleting a library."""
        # Arrange - create a library
        library_data = {
            "name": "to-delete",
            "description": "Will be deleted",
            "vector_dimension": 768,
        }
        create_response = await client.post("/api/v1/libraries", json=library_data)
        created = create_response.json()
        library_id = created["library_id"]

        # Act - delete the library
        response = await client.delete(f"/api/v1/libraries/{library_id}")

        # Assert
        assert response.status_code == 204

        # Verify library is gone
        get_response = await client.get(f"/api/v1/libraries/{library_id}")
        assert get_response.status_code == 404

    async def test_delete_library_not_found(self, client):
        """Test deleting non-existent library returns 404."""
        # Act
        response = await client.delete("/api/v1/libraries/non-existent-id")

        # Assert
        assert response.status_code == 404
        data = response.json()
        assert data["detail"]["error"] == "resource_not_found"

    async def test_library_crud_flow(self, client):
        """Test complete CRUD flow for a library."""
        # Create
        library_data = {
            "name": "crud-test",
            "description": "CRUD flow test",
            "vector_dimension": 1536,
            "index_type": "hnsw",
            "index_config": {"M": 16, "ef_construction": 200},
            "metadata": {"source": "test"},
        }
        create_response = await client.post("/api/v1/libraries", json=library_data)
        assert create_response.status_code == 201
        created = create_response.json()
        library_id = created["library_id"]

        # Read
        get_response = await client.get(f"/api/v1/libraries/{library_id}")
        assert get_response.status_code == 200
        retrieved = get_response.json()
        assert retrieved["name"] == "crud-test"
        assert retrieved["index_type"] == "hnsw"
        assert retrieved["index_config"]["M"] == 16

        # Update
        update_data = {
            "description": "Updated description",
            "metadata": {"source": "test", "updated": True},
        }
        update_response = await client.put(f"/api/v1/libraries/{library_id}", json=update_data)
        assert update_response.status_code == 200
        updated = update_response.json()
        assert updated["description"] == "Updated description"
        assert updated["metadata"]["updated"] is True

        # Delete
        delete_response = await client.delete(f"/api/v1/libraries/{library_id}")
        assert delete_response.status_code == 204

        # Verify deletion
        final_get = await client.get(f"/api/v1/libraries/{library_id}")
        assert final_get.status_code == 404
