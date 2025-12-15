"""Integration tests for upload frontend HTML endpoints.

Tests the web frontend upload functionality including:
- Library selection dropdown
- File upload handling
- Progress status tracking
- Integration with ingestion API
"""

import io
import zipfile
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient, Response

from src.web.main import create_web_app


@pytest.fixture
async def web_client(test_db, override_dependencies):
    """Create async test client for web app.

    This client tests the web frontend mounted at /web in the monolith,
    but we test it standalone here for isolation.
    """
    web_app = create_web_app()

    # Override dependencies for web app too
    # Note: Web app uses the VectorDB client internally via get_vectordb_client()
    # which connects to http://localhost:8000 by default. For integration tests,
    # we need to ensure it connects to our test app.
    # For now, we'll mock the VectorDB client responses.

    transport = ASGITransport(app=web_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


class TestLibrarySelectEndpoint:
    """Test suite for library selection dropdown endpoint."""

    async def test_library_select_with_libraries(self, web_client):
        """Test library select returns dropdown when libraries exist."""
        # We need to mock the VectorDB client since web app calls it
        mock_libraries = [
            {
                "library_id": "lib-1",
                "name": "test-library-1",
                "vector_dimension": 768,
                "index_type": "flat",
            },
            {
                "library_id": "lib-2",
                "name": "test-library-2",
                "vector_dimension": 384,
                "index_type": "hnsw",
            },
        ]

        with patch("src.web.html.upload.get_vectordb_client") as mock_client:
            # Mock the client's list_libraries method
            mock_instance = AsyncMock()
            mock_instance.__aenter__.return_value = mock_instance
            mock_instance.__aexit__.return_value = None
            mock_instance.list_libraries.return_value = mock_libraries
            mock_client.return_value = mock_instance

            # Act
            response = await web_client.get("/html/library-select")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check HTML structure
            assert "<select" in html
            assert 'id="library-select"' in html
            assert "Select a library..." in html

            # Check both libraries are present
            assert "test-library-1" in html
            assert "lib-1" in html
            assert "dim: 768" in html
            assert "index: flat" in html

            assert "test-library-2" in html
            assert "lib-2" in html
            assert "dim: 384" in html
            assert "index: hnsw" in html

    async def test_library_select_no_libraries(self, web_client):
        """Test library select shows message when no libraries exist."""
        with patch("src.web.html.upload.get_vectordb_client") as mock_client:
            # Mock empty library list
            mock_instance = AsyncMock()
            mock_instance.__aenter__.return_value = mock_instance
            mock_instance.__aexit__.return_value = None
            mock_instance.list_libraries.return_value = []
            mock_client.return_value = mock_instance

            # Act
            response = await web_client.get("/html/library-select")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check message is shown
            assert "No libraries available" in html
            assert "create a library" in html
            assert "/web/static/libraries.html" in html

    async def test_library_select_error_handling(self, web_client):
        """Test library select handles errors gracefully."""
        with patch("src.web.html.upload.get_vectordb_client") as mock_client:
            # Mock an error
            mock_instance = AsyncMock()
            mock_instance.__aenter__.return_value = mock_instance
            mock_instance.__aexit__.return_value = None
            mock_instance.list_libraries.side_effect = Exception("Database connection failed")
            mock_client.return_value = mock_instance

            # Act
            response = await web_client.get("/html/library-select")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check error message
            assert "Error loading libraries" in html
            assert "Database connection failed" in html


class TestUploadEndpoint:
    """Test suite for file upload endpoint."""

    def create_test_zip(self) -> io.BytesIO:
        """Create a test ZIP file in memory."""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            zip_file.writestr("test_file.txt", "This is test content")
            zip_file.writestr("document.md", "# Test Document\n\nSome markdown content")
        zip_buffer.seek(0)
        return zip_buffer

    async def test_upload_success(self, web_client, tmp_path):
        """Test successful file upload returns progress tracking HTML."""
        # Create test ZIP file
        zip_file = self.create_test_zip()

        # Mock the ingestion API call
        mock_response = {
            "message": "File uploaded successfully: test.zip",
            "workflow_id": "ingest-test-123",
            "workflow_run_id": "run-456",
            "status": "accepted",
        }

        # Mock the httpx AsyncClient context manager and post method
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post.return_value = Response(202, json=mock_response)
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.post(
                "/html/upload",
                data={"library_id": "lib-123"},
                files={"file": ("test.zip", zip_file, "application/zip")},
            )

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check success message
            assert "Upload Started" in html
            assert "test.zip" in html
            assert "ingest-test-123" in html

            # Check progress tracking is set up
            assert "progress-container" in html
            assert 'hx-get="/web/html/upload-status/ingest-test-123"' in html
            assert 'hx-trigger="load, every 2s"' in html

    async def test_upload_invalid_file_type(self, web_client):
        """Test uploading non-ZIP file returns error."""
        # Create a non-ZIP file
        txt_file = io.BytesIO(b"This is not a ZIP file")

        # Act
        response = await web_client.post(
            "/html/upload",
            data={"library_id": "lib-123"},
            files={"file": ("test.txt", txt_file, "text/plain")},
        )

        # Assert
        assert response.status_code == 200
        html = response.text

        # Check error message
        assert "Invalid File Type" in html
        assert "Only ZIP files are supported" in html

    async def test_upload_missing_library_id(self, web_client):
        """Test uploading without library_id fails validation."""
        # Create test ZIP file
        zip_file = self.create_test_zip()

        # Act - no library_id provided
        response = await web_client.post(
            "/html/upload",
            files={"file": ("test.zip", zip_file, "application/zip")},
        )

        # Assert - FastAPI should return 422 for missing required field
        assert response.status_code == 422

    async def test_upload_ingestion_api_failure(self, web_client):
        """Test handling of ingestion API failure."""
        # Create test ZIP file
        zip_file = self.create_test_zip()

        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post.return_value = Response(
                500,
                json={"detail": "Internal server error"},
            )
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.post(
                "/html/upload",
                data={"library_id": "lib-123"},
                files={"file": ("test.zip", zip_file, "application/zip")},
            )

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check error message
            assert "Upload Failed" in html
            assert "Server returned: 500" in html

    async def test_upload_exception_handling(self, web_client):
        """Test handling of unexpected exceptions during upload."""
        # Create test ZIP file
        zip_file = self.create_test_zip()

        # Mock the httpx AsyncClient to raise exception
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post.side_effect = Exception("Network error")
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.post(
                "/html/upload",
                data={"library_id": "lib-123"},
                files={"file": ("test.zip", zip_file, "application/zip")},
            )

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check error message
            assert "Upload Failed" in html
            assert "Network error" in html


class TestUploadStatusEndpoint:
    """Test suite for upload status tracking endpoint."""

    async def test_status_running(self, web_client):
        """Test status display for running workflow."""
        mock_status = {
            "status": "running",
            "current_step": "chunking",
            "progress": 60,
            "files_processed": 10,
            "chunks_created": 150,
            "embeddings_created": 100,
            "chunks_indexed": 50,
            "errors": [],
            "detection_errors": 0,
            "chunking_errors": 0,
            "embedding_errors": 0,
            "indexing_errors": 0,
            "total_errors": 0,
        }

        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status)
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check progress bar
            assert "60%" in html
            assert "Chunking documents" in html

            # Check stats
            assert "10" in html  # files processed
            assert "150" in html  # chunks created
            assert "100" in html  # embeddings
            assert "50" in html  # indexed

            # Check it's still polling (not stopped)
            assert 'hx-trigger="none"' not in html

    async def test_status_completed(self, web_client):
        """Test status display for completed workflow."""
        mock_status = {
            "status": "completed",
            "current_step": "done",
            "progress": 100,
            "files_processed": 25,
            "chunks_created": 500,
            "embeddings_created": 500,
            "chunks_indexed": 500,
            "errors": [],
            "total_errors": 0,
        }

        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status)
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check completion message
            assert "100%" in html
            assert "Processing Complete" in html
            assert "successfully indexed" in html

            # Check polling is stopped
            assert 'hx-trigger="none"' in html

    async def test_status_failed(self, web_client):
        """Test status display for failed workflow."""
        mock_status = {
            "status": "failed",
            "current_step": "generating_embeddings",
            "progress": 75,
            "files_processed": 20,
            "chunks_created": 300,
            "embeddings_created": 200,
            "chunks_indexed": 0,
            "errors": ["Cohere API rate limit exceeded", "Timeout after 3 retries"],
            "total_errors": 2,
        }

        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status)
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check failure message
            assert "Processing Failed" in html

            # Check errors are displayed
            assert "2 Error(s) Occurred" in html
            assert "Cohere API rate limit exceeded" in html
            assert "Timeout after 3 retries" in html

            # Check polling is stopped
            assert 'hx-trigger="none"' in html

    async def test_status_with_partial_errors(self, web_client):
        """Test status display with some errors but still running."""
        mock_status = {
            "status": "running",
            "current_step": "indexing",
            "progress": 90,
            "files_processed": 30,
            "chunks_created": 450,
            "embeddings_created": 445,
            "chunks_indexed": 400,
            "errors": [
                "Detection failed for corrupt_file.txt: Invalid encoding",
                "Chunking failed for large_file.pdf: File too large",
                "Embedding failed for empty.txt: No content",
            ],
            "detection_errors": 1,
            "chunking_errors": 1,
            "embedding_errors": 1,
            "total_errors": 3,
        }

        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status)
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check progress continues
            assert "90%" in html
            assert "Indexing into database" in html

            # Check error display
            assert "3 Error(s) Occurred" in html
            assert "Detection failed" in html
            assert "Chunking failed" in html
            assert "Embedding failed" in html

    async def test_status_api_error(self, web_client):
        """Test handling of status API errors."""
        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(404, json={"detail": "Workflow not found"})
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check error message
            assert "Failed to fetch status" in html

    async def test_status_exception_handling(self, web_client):
        """Test handling of unexpected exceptions."""
        # Mock the httpx AsyncClient
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.side_effect = Exception("Connection timeout")
            mock_client_class.return_value = mock_client

            # Act
            response = await web_client.get("/html/upload-status/test-workflow-id")

            # Assert
            assert response.status_code == 200
            html = response.text

            # Check error message
            assert "Status Check Failed" in html
            assert "Connection timeout" in html


class TestUploadFlowIntegration:
    """Test the complete upload flow from start to finish."""

    def create_test_zip(self) -> io.BytesIO:
        """Create a test ZIP file in memory."""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            zip_file.writestr("doc1.txt", "Content 1")
            zip_file.writestr("doc2.txt", "Content 2")
        zip_buffer.seek(0)
        return zip_buffer

    async def test_complete_upload_flow(self, web_client):
        """Test complete flow: select library -> upload -> track progress -> complete."""
        # Step 1: Get library selection dropdown
        with patch("src.web.html.upload.get_vectordb_client") as mock_client:
            mock_instance = AsyncMock()
            mock_instance.__aenter__.return_value = mock_instance
            mock_instance.__aexit__.return_value = None
            mock_instance.list_libraries.return_value = [
                {
                    "library_id": "lib-test",
                    "name": "test-library",
                    "vector_dimension": 768,
                    "index_type": "flat",
                }
            ]
            mock_client.return_value = mock_instance

            select_response = await web_client.get("/html/library-select")
            assert select_response.status_code == 200
            assert "lib-test" in select_response.text

        # Step 2: Upload file
        zip_file = self.create_test_zip()
        mock_upload_response = {
            "workflow_id": "ingest-flow-test",
            "workflow_run_id": "run-123",
            "status": "accepted",
        }

        # Mock the httpx AsyncClient for upload
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post.return_value = Response(202, json=mock_upload_response)
            mock_client_class.return_value = mock_client

            upload_response = await web_client.post(
                "/html/upload",
                data={"library_id": "lib-test"},
                files={"file": ("test.zip", zip_file, "application/zip")},
            )

            assert upload_response.status_code == 200
            assert "ingest-flow-test" in upload_response.text

        # Step 3: Track progress (running)
        mock_status_running = {
            "status": "running",
            "current_step": "chunking",
            "progress": 50,
            "files_processed": 2,
            "chunks_created": 10,
            "embeddings_created": 0,
            "chunks_indexed": 0,
            "errors": [],
            "total_errors": 0,
        }

        # Mock the httpx AsyncClient for status
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status_running)
            mock_client_class.return_value = mock_client

            status_response = await web_client.get("/html/upload-status/ingest-flow-test")

            assert status_response.status_code == 200
            assert "50%" in status_response.text
            assert 'hx-trigger="none"' not in status_response.text  # Still polling

        # Step 4: Track progress (completed)
        mock_status_completed = {
            "status": "completed",
            "current_step": "done",
            "progress": 100,
            "files_processed": 2,
            "chunks_created": 10,
            "embeddings_created": 10,
            "chunks_indexed": 10,
            "errors": [],
            "total_errors": 0,
        }

        # Mock the httpx AsyncClient for final status
        with patch("src.web.html.upload.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.get.return_value = Response(200, json=mock_status_completed)
            mock_client_class.return_value = mock_client

            final_response = await web_client.get("/html/upload-status/ingest-flow-test")

            assert final_response.status_code == 200
            assert "100%" in final_response.text
            assert "Processing Complete" in final_response.text
            assert 'hx-trigger="none"' in final_response.text  # Polling stopped
