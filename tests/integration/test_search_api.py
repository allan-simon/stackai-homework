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
    """Create a test document with content for offset-based chunks."""
    # Content includes all strings needed by the tests
    # Offsets: Target chunk=0-12, Perfect match=12-25, Close match=25-36, Medium match=36-48,
    #          Poor match=48-58, Python chunk=58-70, Python old=70-80, JavaScript chunk=80-97, Test chunk=97-107
    content = "Target chunkPerfect matchClose matchMedium matchPoor matchPython chunkPython oldJavaScript chunkTest chunk"
    document_data = {
        "title": "Test Document",
        "content": content,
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
        # Create a chunk with a specific vector (offset 0-12 for "Target chunk")
        chunk_data = {
            "start_offset": 0,
            "end_offset": 12,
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
        # Offsets: "Perfect match"=12-25, "Close match"=25-36, "Medium match"=36-48, "Poor match"=48-58
        chunks = [
            {"start_offset": 12, "end_offset": 25, "vector": [1.0, 0.0, 0.0], "metadata": {}},
            {"start_offset": 25, "end_offset": 36, "vector": [0.9, 0.1, 0.0], "metadata": {}},
            {"start_offset": 36, "end_offset": 48, "vector": [0.5, 0.5, 0.0], "metadata": {}},
            {"start_offset": 48, "end_offset": 58, "vector": [0.0, 1.0, 0.0], "metadata": {}},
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
        # Offsets: Python chunk=58-70, Python old=70-80, JavaScript chunk=80-97
        chunks = [
            {
                "start_offset": 58,
                "end_offset": 70,
                "vector": [1.0, 0.0, 0.0],
                "metadata": {"language": "python", "year": 2024},
            },
            {
                "start_offset": 70,
                "end_offset": 80,
                "vector": [0.9, 0.1, 0.0],
                "metadata": {"language": "python", "year": 2020},
            },
            {
                "start_offset": 80,
                "end_offset": 97,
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
        # Create a chunk (offset 97-107 for "Test chunk")
        chunk_data = {
            "start_offset": 97,
            "end_offset": 107,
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
