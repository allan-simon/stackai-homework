"""Integration tests for Search API endpoint.

Black-box tests using ASGI transport. Uses shared fixtures from conftest.py.
"""

import pytest


@pytest.fixture
async def test_library(client):
    """Create a test library."""
    library_data = {
        "name": "search-test-library",
        "description": "Library for search API testing",
        "vector_dimension": 3,
        "index_type": "flat",
    }
    response = await client.post("/api/v1/libraries", json=library_data)
    assert response.status_code == 201
    return response.json()


@pytest.fixture
async def test_document(client, test_library):
    """Create a test document."""
    document_data = {
        "title": "Test Document",
        "content": "Document for search API testing",
        "metadata": {"source": "test"},
    }
    response = await client.post(
        f"/api/v1/libraries/{test_library['library_id']}/documents",
        json=document_data,
    )
    assert response.status_code == 201
    return response.json()


class TestSearchAPI:
    """Test suite for Search API endpoint."""

    @pytest.mark.asyncio
    async def test_search_returns_similar_vectors(self, client, test_library, test_document):
        """Test that search returns vectors with high similarity."""
        # Create a chunk with a specific vector
        chunk_data = {
            "content": "Target chunk",
            "vector": [1.0, 0.0, 0.0],
            "metadata": {"type": "target"},
        }
        chunk_response = await client.post(
            f"/api/v1/documents/{test_document['document_id']}/chunks",
            json=chunk_data,
        )
        assert chunk_response.status_code == 201

        # Search with the same vector
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 1,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["results"]) == 1
        assert data["results"][0]["score"] > 0.99
        assert data["results"][0]["content"] == "Target chunk"
        assert data["query_dimension"] == 3

    @pytest.mark.asyncio
    async def test_search_returns_top_k_results(self, client, test_library, test_document):
        """Test that search returns k most similar results sorted by score."""
        # Create multiple chunks with varying similarity to [1, 0, 0]
        chunks = [
            {"content": "Perfect match", "vector": [1.0, 0.0, 0.0], "metadata": {}},
            {"content": "Close match", "vector": [0.9, 0.1, 0.0], "metadata": {}},
            {"content": "Medium match", "vector": [0.5, 0.5, 0.0], "metadata": {}},
            {"content": "Poor match", "vector": [0.0, 1.0, 0.0], "metadata": {}},
        ]

        for chunk_data in chunks:
            response = await client.post(
                f"/api/v1/documents/{test_document['document_id']}/chunks",
                json=chunk_data,
            )
            assert response.status_code == 201

        # Search for top 3 results
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 3,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 3
        assert len(data["results"]) == 3

        # Results should be sorted by score (highest first)
        assert data["results"][0]["score"] > data["results"][1]["score"]
        assert data["results"][1]["score"] > data["results"][2]["score"]

        # First result should be the perfect match
        assert data["results"][0]["content"] == "Perfect match"
        assert data["results"][0]["score"] > 0.99

    @pytest.mark.asyncio
    async def test_search_with_metadata_filters(self, client, test_library, test_document):
        """Test that metadata filters are applied correctly."""
        # Create chunks with different metadata
        chunks = [
            {
                "content": "Python chunk",
                "vector": [1.0, 0.0, 0.0],
                "metadata": {"language": "python", "year": 2024},
            },
            {
                "content": "Python old",
                "vector": [0.9, 0.1, 0.0],
                "metadata": {"language": "python", "year": 2020},
            },
            {
                "content": "JavaScript chunk",
                "vector": [0.8, 0.2, 0.0],
                "metadata": {"language": "javascript", "year": 2024},
            },
        ]

        for chunk_data in chunks:
            response = await client.post(
                f"/api/v1/documents/{test_document['document_id']}/chunks",
                json=chunk_data,
            )
            assert response.status_code == 201

        # Search with filter for Python chunks from 2024
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 10,
            "filters": {"language": "python", "year": 2024},
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["results"][0]["content"] == "Python chunk"
        assert data["results"][0]["metadata"]["language"] == "python"
        assert data["results"][0]["metadata"]["year"] == 2024

    @pytest.mark.asyncio
    async def test_search_exclude_vectors_in_response(self, client, test_library, test_document):
        """Test that vectors can be excluded from response for bandwidth savings."""
        # Create a chunk
        chunk_data = {
            "content": "Test chunk",
            "vector": [1.0, 0.0, 0.0],
            "metadata": {},
        }
        response = await client.post(
            f"/api/v1/documents/{test_document['document_id']}/chunks",
            json=chunk_data,
        )
        assert response.status_code == 201

        # Search with include_vectors=False
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 1,
            "include_vectors": False,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert - vector should be empty
        assert response.status_code == 200
        data = response.json()
        assert data["results"][0]["vector"] == []

        # Search with include_vectors=True
        search_data["include_vectors"] = True
        response_with_vectors = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert - vector should be included
        assert response_with_vectors.status_code == 200
        data_with_vectors = response_with_vectors.json()
        assert len(data_with_vectors["results"][0]["vector"]) == 3
        assert data_with_vectors["results"][0]["vector"] == [1.0, 0.0, 0.0]

    @pytest.mark.asyncio
    async def test_search_empty_library_returns_no_results(self, client, test_library):
        """Test that searching an empty library returns no results."""
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 10,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert len(data["results"]) == 0
        assert data["query_dimension"] == 3

    @pytest.mark.asyncio
    async def test_search_nonexistent_library_returns_404(self, client):
        """Test that searching a nonexistent library returns 404."""
        search_data = {
            "query_vector": [1.0, 0.0, 0.0],
            "k": 10,
        }
        response = await client.post(
            "/api/v1/libraries/nonexistent-id/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 404
        data = response.json()
        assert data["detail"]["error"] == "resource_not_found"
        assert data["detail"]["resource_type"] == "Library"

    @pytest.mark.asyncio
    async def test_search_wrong_vector_dimension_returns_400(self, client, test_library):
        """Test that wrong vector dimension returns 400."""
        # Library expects 3D vectors, but query has 2D
        search_data = {
            "query_vector": [1.0, 0.0],
            "k": 10,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert
        assert response.status_code == 400
        data = response.json()
        assert data["detail"]["error"] == "validation_error"
        assert "dimension" in data["detail"]["message"]

    @pytest.mark.asyncio
    async def test_search_invalid_request_returns_422(self, client, test_library):
        """Test that invalid request (missing query_vector) returns 422."""
        # Missing query_vector
        search_data = {
            "k": 10,
        }
        response = await client.post(
            f"/api/v1/libraries/{test_library['library_id']}/search",
            json=search_data,
        )

        # Assert - FastAPI returns 422 for Pydantic validation errors
        assert response.status_code == 422
        data = response.json()
        assert "detail" in data
