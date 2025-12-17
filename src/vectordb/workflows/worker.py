"""Temporal worker for executing RAG workflows and activities.

The worker is responsible for:
1. Connecting to the Temporal server
2. Registering workflows and activities
3. Polling for tasks on the specified task queue
4. Executing workflows and activities when triggered

Activities use the VectorDB SDK to interact with the cluster via API,
not direct database access.

Run this worker as a separate process:
    python -m vectordb.workflows.worker
"""

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from vectordb.config import settings

from .activities import (
    generate_answer_activity,
    generate_embedding_activity,
    rerank_chunks_activity,
    vector_search_activity,
)
from .rag_workflow import RAGWorkflow

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp": "%(asctime)s", "level": "%(levelname)s", "module": "%(name)s", "message": "%(message)s"}',
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


async def run_worker() -> None:
    """Run the Temporal worker.

    This function:
    1. Connects to the Temporal server
    2. Creates a worker for the "rag-tasks" queue
    3. Registers the RAGWorkflow and all activities
    4. Runs the worker (blocks until interrupted)

    The worker runs continuously, polling the Temporal server for tasks
    and executing them when available.

    Activities use the VectorDB SDK to communicate with the cluster via API.
    """
    # Connect to Temporal server
    # Configuration comes from settings (loaded from environment variables)
    logger.info(f"Connecting to Temporal server at {settings.temporal_host}")

    try:
        client = await Client.connect(settings.temporal_host)
        logger.info("Successfully connected to Temporal server")
    except Exception as e:
        logger.error(f"Failed to connect to Temporal server: {e}")
        raise

    # Create worker
    worker = Worker(
        client,
        task_queue="rag-tasks",
        workflows=[RAGWorkflow],
        activities=[
            generate_embedding_activity,
            vector_search_activity,
            rerank_chunks_activity,
            generate_answer_activity,
        ],
    )

    logger.info("Temporal worker started - listening on task queue 'rag-tasks'")
    logger.info("Registered workflows: RAGWorkflow")
    logger.info(
        "Registered activities: generate_embedding_activity, "
        "vector_search_activity, rerank_chunks_activity, generate_answer_activity"
    )
    logger.info("Worker ready to process tasks...")

    try:
        # Run worker (blocks until interrupted)
        await worker.run()
    except KeyboardInterrupt:
        logger.info("Worker interrupted by user - shutting down gracefully")
    except Exception as e:
        logger.error(f"Worker failed: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    """Entry point for running the worker.

    Run with: python -m vectordb.workflows.worker
    """
    logger.info("Starting Temporal worker for RAG workflows...")
    asyncio.run(run_worker())
