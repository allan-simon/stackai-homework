"""Integration tests for Chunk API endpoints.

Uses shared fixtures from conftest.py.
"""

import pytest


@pytest.fixture
async def library(client):
    """Create a test library."""
    library_data = {
        "name": "test-library",
        "description": "Test library for chunks",
        "vector_dimension": 3,
        "index_type": "flat",
    }
    response = await client.post("/api/v1/libraries", json=library_data)
    return response.json()


@pytest.fixture
async def document(client, library):
    """Create a test document."""
    document_data = {
        "title": "Test Document",
        "content": "Document for chunk testing",
    }
    response = await client.post(
        f"/api/v1/libraries/{library['library_id']}/documents",
        json=document_data,
    )
    return response.json()


class TestChunkAPI:
    """Test suite for Chunk API endpoints."""

    async def test_create_chunk_success(self, client, library, document):
        """Test successful chunk creation with offsets."""
        # Document content is "Document for chunk testing" (26 chars)
        # Extract "Document for chunk" (0-19)
        chunk_data = {
            "start_offset": 0,
            "end_offset": 19,
            "vector": [0.1, 0.2, 0.3],
            "metadata": {"chunk_index": 0, "token_count": 5},
        }

        response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )

        assert response.status_code == 201
        data = response.json()
        assert data["content"] == "Document for chunk "  # Extracted from document (includes space)
        assert data["start_offset"] == 0
        assert data["end_offset"] == 19
        assert data["vector"] == [0.1, 0.2, 0.3]
        assert data["document_id"] == document["document_id"]
        assert data["metadata"]["chunk_index"] == 0
        assert "chunk_id" in data
        assert "created_at" in data

    async def test_create_chunk_wrong_vector_dimension(self, client, library, document):
        """Test creating chunk with wrong vector dimension returns 400."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 8,
            "vector": [0.1, 0.2],  # Wrong dimension (should be 3)
        }

        response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )

        assert response.status_code == 400

    async def test_create_chunk_nonexistent_document(self, client, library):
        """Test creating chunk for non-existent document returns 404."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
        }

        response = await client.post(
            "/api/v1/documents/non-existent-document/chunks",
            json=chunk_data,
        )

        assert response.status_code == 404

    async def test_list_chunks_empty(self, client, library, document):
        """Test listing chunks when none exist."""
        response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")

        assert response.status_code == 200
        data = response.json()
        assert "data" in data
        assert "pagination" in data
        assert isinstance(data["data"], list)
        assert len(data["data"]) == 0
        assert data["pagination"]["total_items"] == 0

    async def test_list_chunks_with_data(self, client, library, document):
        """Test listing chunks with data."""
        chunk1 = {
            "start_offset": 0,
            "end_offset": 8,
            "vector": [0.1, 0.2, 0.3],
        }
        chunk2 = {
            "start_offset": 9,
            "end_offset": 17,
            "vector": [0.4, 0.5, 0.6],
        }

        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk1,
        )
        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk2,
        )

        response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")

        assert response.status_code == 200
        data = response.json()
        assert "data" in data
        assert "pagination" in data
        assert len(data["data"]) == 2
        assert data["pagination"]["total_items"] == 2

    async def test_get_chunk_success(self, client, library, document):
        """Test getting a chunk by ID."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
        }
        create_response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )
        created = create_response.json()
        chunk_id = created["chunk_id"]

        response = await client.get(f"/api/v1/chunks/{chunk_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["chunk_id"] == chunk_id
        assert data["content"] == "Document f"  # First 10 chars of "Document for chunk testing"

    async def test_get_chunk_not_found(self, client, library, document):
        """Test getting non-existent chunk returns 404."""
        response = await client.get("/api/v1/chunks/non-existent-id")

        assert response.status_code == 404

    async def test_update_chunk_success(self, client, library, document):
        """Test updating a chunk."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
        }
        create_response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )
        created = create_response.json()
        chunk_id = created["chunk_id"]

        update_data = {
            "content": "Updated content",
            "metadata": {"updated": True},
        }
        response = await client.put(
            f"/api/v1/chunks/{chunk_id}",
            json=update_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["chunk_id"] == chunk_id
        assert data["content"] == "Updated content"
        assert data["metadata"]["updated"] is True
        # Float32 storage precision
        assert len(data["vector"]) == 3
        assert abs(data["vector"][0] - 0.1) < 0.0001
        assert abs(data["vector"][1] - 0.2) < 0.0001
        assert abs(data["vector"][2] - 0.3) < 0.0001

    async def test_update_chunk_vector(self, client, library, document):
        """Test updating chunk vector."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
        }
        create_response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )
        created = create_response.json()
        chunk_id = created["chunk_id"]

        update_data = {"vector": [0.4, 0.5, 0.6]}
        response = await client.put(
            f"/api/v1/chunks/{chunk_id}",
            json=update_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["vector"] == [0.4, 0.5, 0.6]

    async def test_update_chunk_not_found(self, client, library, document):
        """Test updating non-existent chunk returns 404."""
        update_data = {"start_offset": 5, "end_offset": 15}
        response = await client.put(
            "/api/v1/chunks/non-existent-id",
            json=update_data,
        )

        assert response.status_code == 404

    async def test_delete_chunk_success(self, client, library, document):
        """Test deleting a chunk."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
        }
        create_response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )
        created = create_response.json()
        chunk_id = created["chunk_id"]

        response = await client.delete(f"/api/v1/chunks/{chunk_id}")

        assert response.status_code == 204

        get_response = await client.get(f"/api/v1/chunks/{chunk_id}")
        assert get_response.status_code == 404

    async def test_delete_chunk_not_found(self, client, library, document):
        """Test deleting non-existent chunk returns 404."""
        response = await client.delete("/api/v1/chunks/non-existent-id")

        assert response.status_code == 404

    async def test_chunk_crud_flow(self, client, library, document):
        """Test complete CRUD flow for a chunk."""
        chunk_data = {
            "start_offset": 0,
            "end_offset": 10,
            "vector": [0.1, 0.2, 0.3],
            "metadata": {"version": 1},
        }
        create_response = await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk_data,
        )
        assert create_response.status_code == 201
        created = create_response.json()
        chunk_id = created["chunk_id"]

        get_response = await client.get(f"/api/v1/chunks/{chunk_id}")
        assert get_response.status_code == 200
        retrieved = get_response.json()
        assert retrieved["content"] == "Document f"  # Extracted from document

        update_data = {
            "metadata": {"version": 2},
        }
        update_response = await client.put(
            f"/api/v1/chunks/{chunk_id}",
            json=update_data,
        )
        assert update_response.status_code == 200
        updated = update_response.json()
        assert updated["content"] == "Document f"  # Content unchanged (extracted from document)
        assert updated["metadata"]["version"] == 2

        delete_response = await client.delete(f"/api/v1/chunks/{chunk_id}")
        assert delete_response.status_code == 204

        final_get = await client.get(f"/api/v1/chunks/{chunk_id}")
        assert final_get.status_code == 404

    async def test_cascade_delete_document_deletes_chunks(self, client, library, test_db):
        """Test that deleting a document also deletes its chunks.

        Creates two documents with chunks, deletes one, verifies the chunks
        were actually removed from the database using repository layer.
        """
        from vectordb.repositories.chunk import ChunkRepository

        chunk_repo = ChunkRepository(test_db)

        # Create document 1 with chunks
        doc1_data = {
            "title": "Document 1",
            "content": "First document",
        }
        doc1_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=doc1_data,
        )
        doc1 = doc1_response.json()

        chunk1 = {
            "start_offset": 0,
            "end_offset": 5,
            "vector": [0.1, 0.2, 0.3],
        }
        chunk2 = {
            "start_offset": 6,
            "end_offset": 11,
            "vector": [0.4, 0.5, 0.6],
        }
        c1_response = await client.post(
            f"/api/v1/documents/{doc1['document_id']}/chunks",
            json=chunk1,
        )
        c2_response = await client.post(
            f"/api/v1/documents/{doc1['document_id']}/chunks",
            json=chunk2,
        )
        chunk1_id = c1_response.json()["chunk_id"]
        chunk2_id = c2_response.json()["chunk_id"]

        # Create document 2 with chunks (control group)
        doc2_data = {
            "title": "Document 2",
            "content": "Second document",
        }
        doc2_response = await client.post(
            f"/api/v1/libraries/{library['library_id']}/documents",
            json=doc2_data,
        )
        doc2 = doc2_response.json()

        chunk3 = {
            "start_offset": 0,
            "end_offset": 6,
            "vector": [0.7, 0.8, 0.9],
        }
        await client.post(
            f"/api/v1/documents/{doc2['document_id']}/chunks",
            json=chunk3,
        )

        # Verify we have 3 total chunks in the database (via repository)
        all_chunks_before = await chunk_repo.list_all()
        assert len(all_chunks_before) == 3

        # Delete document 1
        delete_response = await client.delete(f"/api/v1/documents/{doc1['document_id']}")
        assert delete_response.status_code == 204

        # Verify doc1's chunks were actually deleted from database
        chunk1_in_db = await chunk_repo.get_by_id(chunk1_id)
        chunk2_in_db = await chunk_repo.get_by_id(chunk2_id)
        assert chunk1_in_db is None, "Chunk 1 should be deleted from database"
        assert chunk2_in_db is None, "Chunk 2 should be deleted from database"

        # Verify only 1 chunk remains in the database
        all_chunks_after = await chunk_repo.list_all()
        assert len(all_chunks_after) == 1
        # Content is not stored in chunks (extracted on-demand), verify offsets instead
        assert all_chunks_after[0].start_offset == 0
        assert all_chunks_after[0].end_offset == 6

    async def test_replace_all_chunks_success(self, client, library, document):
        """Test replacing all chunks in a document."""
        # Document content is "Document for chunk testing" (26 chars)

        # Create initial chunks
        chunk1 = {
            "start_offset": 0,
            "end_offset": 8,
            "vector": [0.1, 0.2, 0.3],
        }
        chunk2 = {
            "start_offset": 9,
            "end_offset": 17,
            "vector": [0.4, 0.5, 0.6],
        }
        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk1,
        )
        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk2,
        )

        # Verify we have 2 chunks
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        assert len(list_response.json()["data"]) == 2

        # Replace with new chunks
        replace_data = {
            "chunks": [
                {
                    "start_offset": 0,
                    "end_offset": 12,
                    "vector": [0.7, 0.8, 0.9],
                    "metadata": {"chunk_index": 0},
                },
                {
                    "start_offset": 13,
                    "end_offset": 20,
                    "vector": [1.0, 1.1, 1.2],
                    "metadata": {"chunk_index": 1},
                },
                {
                    "start_offset": 21,
                    "end_offset": 26,
                    "vector": [1.3, 1.4, 1.5],
                    "metadata": {"chunk_index": 2},
                },
            ]
        }

        response = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 3

        # Verify new chunks
        assert data[0]["start_offset"] == 0
        assert data[0]["end_offset"] == 12
        assert data[0]["content"] == "Document for"
        assert data[0]["vector"] == [0.7, 0.8, 0.9]
        assert data[0]["metadata"]["chunk_index"] == 0

        assert data[1]["start_offset"] == 13
        assert data[1]["end_offset"] == 20
        assert data[1]["content"] == "chunk t"
        assert data[1]["vector"] == [1.0, 1.1, 1.2]

        assert data[2]["start_offset"] == 21
        assert data[2]["end_offset"] == 26
        assert data[2]["content"] == "sting"  # "Document for chunk testing"[21:26]
        assert data[2]["vector"] == [1.3, 1.4, 1.5]

        # Verify old chunks are gone by listing
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        list_data = list_response.json()["data"]
        assert len(list_data) == 3
        # Verify none of the old vectors are present
        old_vectors = [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]
        for chunk in list_data:
            assert chunk["vector"] not in old_vectors

    async def test_replace_all_chunks_with_empty_list(self, client, library, document):
        """Test replacing all chunks with empty list deletes all chunks."""
        # Create initial chunks
        chunk1 = {
            "start_offset": 0,
            "end_offset": 8,
            "vector": [0.1, 0.2, 0.3],
        }
        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk1,
        )

        # Verify we have 1 chunk
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        assert len(list_response.json()["data"]) == 1

        # Replace with empty list
        replace_data = {"chunks": []}

        response = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 0

        # Verify no chunks remain
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        assert len(list_response.json()["data"]) == 0

    async def test_replace_all_chunks_validation_fails(self, client, library, document):
        """Test that if any chunk validation fails, no changes are made."""
        # Create initial chunks
        chunk1 = {
            "start_offset": 0,
            "end_offset": 8,
            "vector": [0.1, 0.2, 0.3],
        }
        await client.post(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=chunk1,
        )

        # Verify we have 1 chunk
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        original_chunks = list_response.json()["data"]
        assert len(original_chunks) == 1

        # Try to replace with invalid chunks (wrong vector dimension)
        replace_data = {
            "chunks": [
                {
                    "start_offset": 0,
                    "end_offset": 8,
                    "vector": [0.7, 0.8, 0.9],  # Valid
                    "metadata": {"chunk_index": 0},
                },
                {
                    "start_offset": 9,
                    "end_offset": 17,
                    "vector": [1.0, 1.1],  # Invalid - wrong dimension
                    "metadata": {"chunk_index": 1},
                },
            ]
        }

        response = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )

        # Should fail validation
        assert response.status_code == 400

        # Verify original chunk is still there (no changes made)
        list_response = await client.get(f"/api/v1/documents/{document['document_id']}/chunks")
        chunks_after = list_response.json()["data"]
        assert len(chunks_after) == 1
        assert chunks_after[0]["chunk_id"] == original_chunks[0]["chunk_id"]
        # Float32 storage precision
        assert abs(chunks_after[0]["vector"][0] - 0.1) < 0.0001
        assert abs(chunks_after[0]["vector"][1] - 0.2) < 0.0001
        assert abs(chunks_after[0]["vector"][2] - 0.3) < 0.0001

    async def test_replace_all_chunks_invalid_offsets(self, client, library, document):
        """Test that invalid offsets are rejected."""
        replace_data = {
            "chunks": [
                {
                    "start_offset": 10,
                    "end_offset": 5,  # Invalid: end < start
                    "vector": [0.1, 0.2, 0.3],
                }
            ]
        }

        response = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )

        # Should fail validation (422 from Pydantic or 400 from service)
        assert response.status_code in [400, 422]

    async def test_replace_all_chunks_nonexistent_document(self, client, library):
        """Test replacing chunks for non-existent document returns 404."""
        replace_data = {
            "chunks": [
                {
                    "start_offset": 0,
                    "end_offset": 10,
                    "vector": [0.1, 0.2, 0.3],
                }
            ]
        }

        response = await client.put(
            "/api/v1/documents/non-existent-document/chunks",
            json=replace_data,
        )

        assert response.status_code == 404

    async def test_replace_all_chunks_idempotent(self, client, library, document):
        """Test that PUT endpoint is idempotent - same request gives same result."""
        replace_data = {
            "chunks": [
                {
                    "start_offset": 0,
                    "end_offset": 8,
                    "vector": [0.1, 0.2, 0.3],
                    "metadata": {"chunk_index": 0},
                },
                {
                    "start_offset": 9,
                    "end_offset": 17,
                    "vector": [0.4, 0.5, 0.6],
                    "metadata": {"chunk_index": 1},
                },
            ]
        }

        # First replace
        response1 = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )
        assert response1.status_code == 200
        data1 = response1.json()

        # Second replace with same data
        response2 = await client.put(
            f"/api/v1/documents/{document['document_id']}/chunks",
            json=replace_data,
        )
        assert response2.status_code == 200
        data2 = response2.json()

        # Should have same number of chunks
        assert len(data1) == len(data2) == 2

        # Content and vectors should be the same
        assert data1[0]["content"] == data2[0]["content"]
        assert data1[1]["content"] == data2[1]["content"]
        assert data1[0]["vector"] == data2[0]["vector"]
        assert data1[1]["vector"] == data2[1]["vector"]
