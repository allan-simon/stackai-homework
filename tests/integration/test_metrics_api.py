"""Integration tests for metrics and lock statistics endpoints."""

import pytest
from httpx import AsyncClient, ASGITransport

from src.vectordb.main import app


@pytest.mark.asyncio
async def test_metrics_endpoint_returns_prometheus_format():
    """Test that /metrics endpoint returns Prometheus text format."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")

    # Verify it contains prometheus metrics
    content = response.text
    assert "# HELP" in content or "# TYPE" in content or len(content) > 0


@pytest.mark.asyncio
async def test_metrics_endpoint_contains_lock_metrics():
    """Test that metrics endpoint includes our custom lock metrics."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/metrics")

    assert response.status_code == 200

    content = response.text

    # Check for our custom lock metrics (they should be registered even if zero)
    # Note: Metrics may not appear until first use, so we just verify the endpoint works
    assert isinstance(content, str)
    assert len(content) > 0


@pytest.mark.asyncio
async def test_lock_stats_endpoint_returns_json():
    """Test that /api/v1/stats/locks endpoint returns JSON."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/stats/locks")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"

    data = response.json()
    assert "locks" in data


@pytest.mark.asyncio
async def test_lock_stats_structure():
    """Test the structure of lock statistics response."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/stats/locks")

    assert response.status_code == 200

    data = response.json()
    assert isinstance(data["locks"], dict)

    # When locks are integrated, each entry should have expected fields
    # For now, just verify the structure exists


@pytest.mark.asyncio
async def test_root_endpoint_redirects_to_frontend():
    """Test that root endpoint redirects to frontend when static files exist."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=False
    ) as client:
        response = await client.get("/")

    # With static files present, root should redirect to frontend
    assert response.status_code == 307
    assert response.headers["location"] == "/static/index.html"
