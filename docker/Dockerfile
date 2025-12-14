FROM python:3.14-slim

# Install UV (fast Python package manager)
RUN pip install uv

WORKDIR /app

# Copy dependency files, source code, and static files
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
CMD ["uv", "run", "uvicorn", "src.vectordb.main:app", "--host", "0.0.0.0", "--port", "8000"]
