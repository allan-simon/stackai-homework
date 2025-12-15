FROM python:3.14-slim

# Build arguments (passed from CI/CD)
ARG VERSION=dev
ARG VCS_REF=unknown
ARG BUILD_DATE=unknown

# Make build args available as environment variables at runtime
ENV APP_VERSION=${VERSION} \
    APP_VCS_REF=${VCS_REF} \
    APP_BUILD_DATE=${BUILD_DATE}

# Install UV (fast Python package manager)
RUN pip install uv

WORKDIR /app

# Copy dependency files and source code
COPY pyproject.toml ./
COPY src/ ./src/
COPY static/ ./static/

# Install dependencies with UV (10-100x faster than pip)
RUN uv sync --frozen --no-dev || uv sync --no-dev

# Create data directory for SQLite
RUN mkdir -p /app/data

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run application
# Using monolith entry point (src.main:app) which combines all services
# For microservice mode, override CMD in docker-compose or K8s to use:
#   - VectorDB only: uvicorn src.vectordb.main:app
#   - Ingestion only: uvicorn src.ingestion.main:app
CMD ["uv", "run", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
