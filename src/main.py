"""
Monolith entry point for Homework Stack-AI Vector Database.

This module combines multiple services into a single FastAPI application:
- VectorDB (core): Main vector database service with CRUD and search APIs
- Ingestion (future): Document ingestion service with ZIP upload and processing

Deployment modes:
1. Monolith (this file): Run all services in a single process
   - Usage: uvicorn src.main:app
   - URLs: /api/v1/* (vectordb), /ingest/api/v1/* (ingestion)

2. Microservices: Run services independently in separate processes/pods
   - VectorDB: python -m vectordb.main → /api/v1/*
   - Ingestion: python -m ingestion.main → /api/v1/*

This architecture allows:
- Simple deployment for development (monolith)
- Independent scaling in production (microservices in K8s)
- Same Docker image, different entry points
"""

from vectordb.main import create_vectordb_app

# Create the combined application
# VectorDB is the main/core service, so it's at the root (no prefix)
app = create_vectordb_app()

# Future: Mount ingestion service when implemented
# from ingestion.main import create_ingestion_app
# app.mount("/ingest", create_ingestion_app())

# The app is now ready to be run with:
# uvicorn src.main:app --host 0.0.0.0 --port 8000
