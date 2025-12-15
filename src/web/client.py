"""
VectorDB SDK Client Configuration for Web Service

This module provides a configured SDK client instance for the web service
to interact with the VectorDB API.
"""

import os

from vectordb_sdk import VectorDBClient


def get_vectordb_client() -> VectorDBClient:
    """
    Get configured VectorDB SDK client.

    The client connects to the VectorDB service, which can be:
    - In monolith mode: Same process, internal routing
    - In microservices mode: Different service URL

    Returns:
        VectorDBClient: Configured client instance
    """
    # In monolith mode, VectorDB is at the root
    # In microservices mode, use environment variable
    base_url = os.getenv("VECTORDB_URL", "http://localhost:8000")

    return VectorDBClient(base_url=base_url)
