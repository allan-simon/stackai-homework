"""
Monolith entry point for Homework Stack-AI Vector Database.

This module combines multiple services into a single FastAPI application:
- VectorDB (root): Main vector database service with CRUD and search APIs
- Web (/web): Frontend service with static files and HTMX endpoints
- Ingestion (/ingest): Document ingestion service with ZIP upload and processing

Deployment modes:
1. Monolith (this file): Run all services in a single process
   - Usage: uvicorn src.main:app
   - URLs:
     - VectorDB: /, /api/v1/*, /health, /ready, /metrics, /raft/*
     - Web: /web/, /web/static/*, /web/html/*
     - Ingestion: /ingest/*, /ingest/api/v1/*

2. Microservices: Run services independently in separate processes/pods
   - VectorDB: uvicorn src.vectordb.main:app → /, /api/v1/*, /health, /ready, /metrics
   - Web: uvicorn src.web.main:app → /, /static/*, /html/*
   - Ingestion: uvicorn src.ingestion.main:app → /, /api/v1/*

This architecture allows:
- Simple deployment for development (monolith)
- Independent scaling in production (microservices in K8s)
- Same Docker image, different entry points
"""

from ingestion.main import create_ingestion_app
from vectordb.main import create_vectordb_app
from web.main import create_web_app

# Create monolith using VectorDB as base (it has lifespan, middleware, etc)
# Then mount web and ingestion services as sub-apps
# Note: We use vectordb as the base because it has the lifespan context manager
# for database initialization, index recovery, and Temporal connection
app = create_vectordb_app()

# Update app metadata for monolith
app.title = "Homework Stack-AI Vector Database - Monolith"
app.description = "Combined VectorDB + Web + Ingestion services"

# Mount Web frontend at /web
web_app = create_web_app()
app.mount("/web", web_app)

# Mount Ingestion service at /ingest
ingestion_app = create_ingestion_app()
app.mount("/ingest", ingestion_app)

# The app is now ready to be run with:
# uvicorn src.main:app --host 0.0.0.0 --port 8000
