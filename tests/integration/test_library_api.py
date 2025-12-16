"""Integration tests for Library API endpoints.

Uses shared fixtures from conftest.py.
"""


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
        assert "data" in data
        assert "pagination" in data
        assert isinstance(data["data"], list)
        assert len(data["data"]) == 0
        assert data["pagination"]["total_items"] == 0
        assert data["pagination"]["total_pages"] == 0
        assert data["pagination"]["page"] == 1
        assert data["pagination"]["page_size"] == 100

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
        assert "data" in data
        assert "pagination" in data
        assert len(data["data"]) == 2
        # Libraries should be ordered by created_at DESC (newest first)
        assert data["data"][0]["name"] == "library-2"
        assert data["data"][1]["name"] == "library-1"
        assert data["pagination"]["total_items"] == 2
        assert data["pagination"]["total_pages"] == 1
        assert data["pagination"]["has_next"] is False
        assert data["pagination"]["has_previous"] is False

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

    async def test_list_libraries_pagination(self, client):
        """Test pagination for list libraries endpoint with multiple pages."""
        # Arrange - create 150 libraries to span multiple pages (page_size = 100)
        for i in range(150):
            library_data = {
                "name": f"library-{i:03d}",  # Zero-padded for consistent sorting
                "description": f"Library {i}",
                "vector_dimension": 768,
            }
            await client.post("/api/v1/libraries", json=library_data)

        # Act & Assert - Test page 1 (should have 100 items)
        response_page1 = await client.get("/api/v1/libraries?page=1")
        assert response_page1.status_code == 200
        data_page1 = response_page1.json()
        assert data_page1["pagination"]["page"] == 1
        assert data_page1["pagination"]["page_size"] == 100
        assert data_page1["pagination"]["total_items"] == 150
        assert data_page1["pagination"]["total_pages"] == 2
        assert data_page1["pagination"]["has_next"] is True
        assert data_page1["pagination"]["has_previous"] is False
        assert len(data_page1["data"]) == 100

        # Test page 2 (should have 50 items)
        response_page2 = await client.get("/api/v1/libraries?page=2")
        assert response_page2.status_code == 200
        data_page2 = response_page2.json()
        assert data_page2["pagination"]["page"] == 2
        assert data_page2["pagination"]["page_size"] == 100
        assert data_page2["pagination"]["total_items"] == 150
        assert data_page2["pagination"]["total_pages"] == 2
        assert data_page2["pagination"]["has_next"] is False
        assert data_page2["pagination"]["has_previous"] is True
        assert len(data_page2["data"]) == 50

        # Test page 3 (should be empty)
        response_page3 = await client.get("/api/v1/libraries?page=3")
        assert response_page3.status_code == 200
        data_page3 = response_page3.json()
        assert data_page3["pagination"]["page"] == 3
        assert len(data_page3["data"]) == 0

        # Verify no duplicate items across pages
        page1_names = {lib["name"] for lib in data_page1["data"]}
        page2_names = {lib["name"] for lib in data_page2["data"]}
        assert len(page1_names & page2_names) == 0  # No overlap

    async def test_document_creation_updates_count(self, client):
        """Test that creating documents updates document_count."""
        # Create library
        library_data = {
            "name": "test-library-counts",
            "description": "Test library for count tracking",
            "vector_dimension": 768,
            "index_type": "flat",
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Verify initial count is 0
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 0

        # Create first document
        doc1 = {"title": "Document 1", "content": "Content 1"}
        response = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc1)
        assert response.status_code == 201

        # Verify count is 1
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 1

        # Create second document
        doc2 = {"title": "Document 2", "content": "Content 2"}
        response = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc2)
        assert response.status_code == 201

        # Verify count is 2
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 2

    async def test_document_deletion_updates_count(self, client):
        """Test that deleting documents updates document_count."""
        # Create library
        library_data = {
            "name": "test-delete-counts",
            "description": "Test library",
            "vector_dimension": 768,
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Create two documents
        doc1 = {"title": "Doc 1", "content": "Content 1"}
        doc2 = {"title": "Doc 2", "content": "Content 2"}

        response1 = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc1)
        doc1_id = response1.json()["document_id"]

        response2 = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc2)
        doc2_id = response2.json()["document_id"]

        # Verify count is 2
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 2

        # Delete first document
        response = await client.delete(f"/api/v1/documents/{doc1_id}")
        assert response.status_code == 204

        # Verify count is 1
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 1

        # Delete second document
        response = await client.delete(f"/api/v1/documents/{doc2_id}")
        assert response.status_code == 204

        # Verify count is 0
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 0

    async def test_chunk_creation_updates_count(self, client):
        """Test that creating chunks updates chunk_count."""
        # Create library
        library_data = {
            "name": "test-chunk-counts",
            "description": "Test library",
            "vector_dimension": 768,
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Create a document
        doc = {"title": "Doc with chunks", "content": "Content"}
        doc_response = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc)
        doc_id = doc_response.json()["document_id"]

        # Verify initial chunk count is 0
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 0

        # Create first chunk
        chunk1 = {
            "start_offset": 0,
            "end_offset": 7,
            "vector": [0.1] * 768,
            "metadata": {"position": 0},
        }
        response = await client.post(f"/api/v1/documents/{doc_id}/chunks", json=chunk1)
        assert response.status_code == 201

        # Verify count is 1
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 1

        # Create second chunk
        chunk2 = {
            "start_offset": 0,
            "end_offset": 7,
            "vector": [0.2] * 768,
            "metadata": {"position": 1},
        }
        response = await client.post(f"/api/v1/documents/{doc_id}/chunks", json=chunk2)
        assert response.status_code == 201

        # Verify count is 2
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 2

    async def test_chunk_deletion_updates_count(self, client):
        """Test that deleting chunks updates chunk_count."""
        # Create library
        library_data = {
            "name": "test-chunk-delete",
            "description": "Test library",
            "vector_dimension": 768,
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Create a document
        doc = {"title": "Doc with chunks", "content": "Content"}
        doc_response = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc)
        doc_id = doc_response.json()["document_id"]

        # Create two chunks
        chunk1 = {"start_offset": 0, "end_offset": 7, "vector": [0.1] * 768}
        chunk2 = {"start_offset": 0, "end_offset": 7, "vector": [0.2] * 768}

        chunk1_response = await client.post(f"/api/v1/documents/{doc_id}/chunks", json=chunk1)
        chunk1_id = chunk1_response.json()["chunk_id"]

        chunk2_response = await client.post(f"/api/v1/documents/{doc_id}/chunks", json=chunk2)
        chunk2_id = chunk2_response.json()["chunk_id"]

        # Verify count is 2
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 2

        # Delete first chunk
        response = await client.delete(f"/api/v1/chunks/{chunk1_id}")
        assert response.status_code == 204

        # Verify count is 1
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 1

        # Delete second chunk
        response = await client.delete(f"/api/v1/chunks/{chunk2_id}")
        assert response.status_code == 204

        # Verify count is 0
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["chunk_count"] == 0

    async def test_cascade_deletion_updates_counts(self, client):
        """Test that cascading deletions correctly update counts with SQL COUNT."""
        # Create library
        library_data = {
            "name": "test-cascade",
            "description": "Test cascade deletion",
            "vector_dimension": 768,
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Create a document
        doc = {"title": "Doc to delete", "content": "Content"}
        doc_response = await client.post(f"/api/v1/libraries/{library_id}/documents", json=doc)
        doc_id = doc_response.json()["document_id"]

        # Create a chunk
        chunk = {"start_offset": 0, "end_offset": 7, "vector": [0.1] * 768}
        await client.post(f"/api/v1/documents/{doc_id}/chunks", json=chunk)

        # Verify counts before deletion
        response = await client.get(f"/api/v1/libraries/{library_id}")
        data = response.json()
        assert data["document_count"] == 1
        assert data["chunk_count"] == 1

        # Delete document (chunks cascade via DB FK)
        response = await client.delete(f"/api/v1/documents/{doc_id}")
        assert response.status_code == 204

        # Verify both counts are 0 (SQL COUNT handles cascade correctly)
        response = await client.get(f"/api/v1/libraries/{library_id}")
        data = response.json()
        assert data["document_count"] == 0
        assert data["chunk_count"] == 0  # ✅ Works correctly with SQL COUNT

    async def test_multiple_documents_and_chunks_count(self, client):
        """Test counts with multiple documents each containing multiple chunks."""
        # Create library
        library_data = {
            "name": "test-multiple",
            "description": "Test multiple docs and chunks",
            "vector_dimension": 768,
        }
        response = await client.post("/api/v1/libraries", json=library_data)
        library_id = response.json()["library_id"]

        # Create two documents
        doc1_response = await client.post(
            f"/api/v1/libraries/{library_id}/documents",
            json={"title": "Doc 1", "content": "Content 1"},
        )
        doc1_id = doc1_response.json()["document_id"]

        doc2_response = await client.post(
            f"/api/v1/libraries/{library_id}/documents",
            json={"title": "Doc 2", "content": "Content 2"},
        )
        doc2_id = doc2_response.json()["document_id"]

        # Verify document count is 2
        response = await client.get(f"/api/v1/libraries/{library_id}")
        assert response.json()["document_count"] == 2

        # Create 2 chunks for doc1
        await client.post(
            f"/api/v1/documents/{doc1_id}/chunks",
            json={"start_offset": 0, "end_offset": 7, "vector": [0.1] * 768},
        )
        await client.post(
            f"/api/v1/documents/{doc1_id}/chunks",
            json={"start_offset": 0, "end_offset": 7, "vector": [0.2] * 768},
        )

        # Create 3 chunks for doc2
        await client.post(
            f"/api/v1/documents/{doc2_id}/chunks",
            json={"start_offset": 0, "end_offset": 7, "vector": [0.3] * 768},
        )
        await client.post(
            f"/api/v1/documents/{doc2_id}/chunks",
            json={"start_offset": 0, "end_offset": 7, "vector": [0.4] * 768},
        )
        await client.post(
            f"/api/v1/documents/{doc2_id}/chunks",
            json={"start_offset": 0, "end_offset": 7, "vector": [0.5] * 768},
        )

        # Verify final counts
        response = await client.get(f"/api/v1/libraries/{library_id}")
        data = response.json()
        assert data["document_count"] == 2
        assert data["chunk_count"] == 5
