"""
Temporal Worker for Ingestion Service

This worker runs the workflows and activities for document ingestion.
It should be run as a separate process/container.

Usage:
    python -m ingestion.workflows.worker
"""

import asyncio
import logging
import os

from temporalio.client import Client
from temporalio.worker import Worker

from .activities import (
    chunk_files,
    detect_content_types,
    generate_embeddings,
    index_chunks,
    unzip_file,
)
from .data_converter import create_data_converter
from .document_ingestion_workflow import DocumentIngestionWorkflow

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def main():
    """Main worker entry point"""
    # Connect to Temporal server
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    logger.info(f"Connecting to Temporal server at {temporal_host}")

    # Create custom data converter (MessagePack + Gzip)
    data_converter = create_data_converter()
    logger.info("Using custom data converter: MessagePack + Gzip")
    logger.info("  - Reduces payload size by 80-90% for embeddings")
    logger.info("  - Solves 2MB Temporal payload limit")

    # Log memory configuration
    logger.info("Worker memory configuration:")
    logger.info("  - max_concurrent_workflow_tasks: 2")
    logger.info("  - max_cached_workflows: 3")
    logger.info("  - max_concurrent_activities: 10")
    logger.info("  Expected peak memory: ~600 MB (3 workflows × 200 MB)")

    client = await Client.connect(temporal_host, data_converter=data_converter)
    logger.info("Connected to Temporal server")

    # Create worker with memory-safe concurrency limits
    worker = Worker(
        client,
        task_queue="ingestion-queue",
        workflows=[DocumentIngestionWorkflow],
        activities=[
            unzip_file,
            detect_content_types,
            chunk_files,
            generate_embeddings,
            index_chunks,
        ],
        # Memory optimization: Limit concurrent workflows to prevent OOM
        # Each workflow holds ~100-200 MB in memory (batches, embeddings, history)
        # With unlimited concurrency, 100+ workflows = 10-20 GB memory usage
        max_concurrent_workflow_tasks=2,  # Max 2 workflows executing simultaneously
        max_cached_workflows=3,  # Keep max 3 workflows in cache
        max_concurrent_activities=10,  # Limit concurrent activities
    )

    logger.info("Starting Temporal worker for ingestion-queue")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
