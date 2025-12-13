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
        """Test that health endpoint returns 200 status code"""
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_check_returns_correct_structure(self, client):
        """Test that health endpoint returns expected JSON structure"""
        response = client.get("/health")
        data = response.json()

        assert "status" in data
        assert "service" in data
        assert "version" in data

    def test_health_check_returns_healthy_status(self, client):
        """Test that health endpoint returns healthy status"""
        response = client.get("/health")
        data = response.json()

        assert data["status"] == "healthy"
        assert data["service"] == "vectordb"
        assert data["version"] == "0.1.0"
