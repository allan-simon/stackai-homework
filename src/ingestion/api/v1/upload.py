"""
Upload endpoint for document ingestion

Accepts ZIP files and triggers Temporal workflows for processing.
"""

from fastapi import APIRouter, UploadFile, File, status
from pydantic import BaseModel

router = APIRouter(tags=["Ingestion"])


class UploadResponse(BaseModel):
    """Response from upload endpoint"""

    message: str
    workflow_id: str | None = None
    status: str


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload ZIP file for ingestion",
    description="""
    Upload a ZIP file containing documents for ingestion.

    The ingestion workflow will:
    1. Extract the ZIP file
    2. Detect content type (text, code, markdown) using LLM
    3. Apply adaptive chunking strategy
    4. Generate embeddings via Cohere API
    5. Index via VectorDB API

    Returns a workflow ID that can be used to track progress.
    """,
)
async def upload_file(
    file: UploadFile = File(..., description="ZIP file containing documents"),
) -> UploadResponse:
    """
    Upload ZIP file for document ingestion.

    This endpoint accepts a ZIP file and triggers a Temporal workflow
    to process the documents. The workflow is durable and will survive
    crashes, retries, and long-running operations.

    Args:
        file: ZIP file upload

    Returns:
        UploadResponse with workflow ID for tracking
    """
    # TODO: Implement in PR 3
    # 1. Validate file type (must be ZIP)
    # 2. Save file temporarily
    # 3. Start Temporal workflow
    # 4. Return workflow ID

    return UploadResponse(
        message="Upload endpoint not yet implemented. Coming in PR 3!",
        workflow_id=None,
        status="not_implemented",
    )


@router.get(
    "/health",
    summary="Ingestion service health check",
    description="Check if the ingestion service is running",
)
async def health_check() -> dict[str, str]:
    """Health check for ingestion service"""
    return {
        "status": "healthy",
        "service": "ingestion",
        "version": "0.1.0",
    }
