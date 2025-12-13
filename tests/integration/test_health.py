"""
Integration tests for health endpoint
"""

import pytest
from fastapi.testclient import TestClient

from vectordb.main import app


class TestHealthEndpoint:
    """Test suite for health check endpoint"""

    @pytest.fixture
    def client(self):
        """Create test client"""
        return TestClient(app)

    def test_health_check_returns_200(self, client):
        """Test that health endpoint returns 200 status code and valid JSON"""
        response = client.get("/health")
        assert response.status_code == 200

        # Verify response is valid JSON
        data = response.json()
        assert isinstance(data, dict)
