"""
Ingestion Service

This service handles document ingestion workflows:
- File upload (ZIP archives)
- Content detection (LLM-based: text vs code)
- Adaptive chunking (semantic for code, sliding window for text)
- Embedding generation (Cohere API)
- Indexing via VectorDB API

The ingestion service is designed to be:
- Extractable: Can be deployed as a separate microservice
- Durable: Uses Temporal workflows for long-running operations
- Observable: Provides progress tracking and status updates
"""

from ..version import __version__

__all__ = ["__version__"]
