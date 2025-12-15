"""
VectorDB SDK Client Configuration for Web Service

This module provides a configured SDK client instance for the web service
to interact with the VectorDB API.
"""

from vectordb_sdk import VectorDBClient
from web.config import settings


def get_vectordb_client() -> VectorDBClient:
    """
    Get configured VectorDB SDK client.

    The client connects to the VectorDB service, which can be:
    - In monolith mode: Same process, internal routing
    - In microservices mode: Different service URL

    Returns:
        VectorDBClient: Configured client instance
    """
    return VectorDBClient(base_url=settings.vectordb_url)
