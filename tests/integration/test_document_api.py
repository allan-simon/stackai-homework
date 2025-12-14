"""Integration tests for Document API endpoints."""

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


@pytest.fixture
async def library(client):
    """Create a test library."""
    library_data = {
        "name": "test-library",
        "description": "Test library for documents",
        "vector_dimension": 768,
        "index_type": "flat",
    }
    response = await client.post("/api/v1/libraries", json=library_data)
    return response.json()


class TestDocumentAPI:
    """Test suite for Document API endpoints."""

    async def test_create_document_success(self, client, library):
        """Test successful document creation."""
        document_data = {
            "title": "Test Document",
            "content": "This is test content for the document.",
            "metadata": {"author": "Test Author", "source": "test"},
        }

        response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )

        assert response.status_code == 201
        data = response.json()
        assert data["title"] == "Test Document"
        assert data["content"] == "This is test content for the document."
        assert data["library_id"] == library["library_id"]
        assert data["metadata"]["author"] == "Test Author"
        assert "document_id" in data
        assert "created_at" in data
        assert data["chunk_ids"] == []

    async def test_create_document_nonexistent_library(self, client):
        """Test creating document in non-existent library returns 404."""
        document_data = {
            "title": "Test Document",
            "content": "Content",
        }

        response = await client.post(
            "/api/v1/libraries/non-existent-library/documents",
            json=document_data,
        )

        assert response.status_code == 404

    async def test_create_document_duplicate_title(self, client, library):
        """Test that creating document with duplicate title in same library returns 409."""
        document_data = {
            "title": "Duplicate Title",
            "content": "First document",
        }

        response1 = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )
        assert response1.status_code == 201

        document_data["content"] = "Second document"
        response2 = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )

        assert response2.status_code == 409

    async def test_list_documents_empty(self, client, library):
        """Test listing documents when none exist."""
        response = await client.get(f"/api/v1/libraries/{library['library_id']}/documents")

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 0

    async def test_list_documents_with_data(self, client, library):
        """Test listing documents with data."""
        doc1 = {
            "title": "Document 1",
            "content": "Content 1",
        }
        doc2 = {
            "title": "Document 2",
            "content": "Content 2",
        }

        await client.post(f"/api/v1/libraries/{library['library_id']}/documents", json=doc1)
        await client.post(f"/api/v1/libraries/{library['library_id']}/documents", json=doc2)

        response = await client.get(f"/api/v1/libraries/{library['library_id']}/documents")

        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2
        titles = {doc["title"] for doc in data}
        assert titles == {"Document 1", "Document 2"}

    async def test_get_document_success(self, client, library):
        """Test getting a document by ID."""
        document_data = {
            "title": "Test Document",
            "content": "Content",
        }
        create_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )
        created = create_response.json()
        document_id = created["document_id"]

        response = await client.get(f"/api/v1/documents/{document_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["document_id"] == document_id
        assert data["title"] == "Test Document"

    async def test_get_document_not_found(self, client, library):
        """Test getting non-existent document returns 404."""
        response = await client.get("/api/v1/documents/non-existent-id")

        assert response.status_code == 404

    async def test_update_document_success(self, client, library):
        """Test updating a document."""
        document_data = {
            "title": "Original Title",
            "content": "Original content",
        }
        create_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )
        created = create_response.json()
        document_id = created["document_id"]

        update_data = {
            "title": "Updated Title",
            "content": "Updated content",
            "metadata": {"updated": True},
        }
        response = await client.put(
            f"/api/v1/documents/{document_id}",
            json=update_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["document_id"] == document_id
        assert data["title"] == "Updated Title"
        assert data["content"] == "Updated content"
        assert data["metadata"]["updated"] is True

    async def test_update_document_not_found(self, client, library):
        """Test updating non-existent document returns 404."""
        update_data = {"title": "Updated Title"}
        response = await client.put(
            "/api/v1/documents/non-existent-id",
            json=update_data,
        )

        assert response.status_code == 404

    async def test_delete_document_success(self, client, library):
        """Test deleting a document."""
        document_data = {
            "title": "To Delete",
            "content": "Will be deleted",
        }
        create_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )
        created = create_response.json()
        document_id = created["document_id"]

        response = await client.delete(f"/api/v1/documents/{document_id}")

        assert response.status_code == 204

        get_response = await client.get(f"/api/v1/documents/{document_id}")
        assert get_response.status_code == 404

    async def test_delete_document_not_found(self, client, library):
        """Test deleting non-existent document returns 404."""
        response = await client.delete("/api/v1/documents/non-existent-id")

        assert response.status_code == 404

    async def test_document_crud_flow(self, client, library):
        """Test complete CRUD flow for a document."""
        document_data = {
            "title": "CRUD Test Document",
            "content": "Initial content",
            "metadata": {"version": 1},
        }
        create_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=document_data,
        )
        assert create_response.status_code == 201
        created = create_response.json()
        document_id = created["document_id"]

        get_response = await client.get(f"/api/v1/documents/{document_id}")
        assert get_response.status_code == 200
        retrieved = get_response.json()
        assert retrieved["title"] == "CRUD Test Document"

        update_data = {
            "content": "Updated content",
            "metadata": {"version": 2},
        }
        update_response = await client.put(
            f"/api/v1/documents/{document_id}",
            json=update_data,
        )
        assert update_response.status_code == 200
        updated = update_response.json()
        assert updated["content"] == "Updated content"
        assert updated["metadata"]["version"] == 2

        delete_response = await client.delete(f"/api/v1/documents/{document_id}")
        assert delete_response.status_code == 204

        final_get = await client.get(f"/api/v1/documents/{document_id}")
        assert final_get.status_code == 404
