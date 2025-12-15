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
from .document_ingestion_workflow import DocumentIngestionWorkflow

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def main():
    """Main worker entry point"""
    # Connect to Temporal server
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    logger.info(f"Connecting to Temporal server at {temporal_host}")

    client = await Client.connect(temporal_host)
    logger.info("Connected to Temporal server")

    # Create worker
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
    )

    logger.info("Starting Temporal worker for ingestion-queue")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
