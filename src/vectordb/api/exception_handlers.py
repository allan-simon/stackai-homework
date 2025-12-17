"""Global exception handlers for FastAPI application.

These handlers convert domain exceptions into appropriate HTTP responses,
eliminating the need for try/catch blocks in endpoint functions.
"""

import logging

from fastapi import Request, status
from fastapi.responses import JSONResponse

from ..domain.exceptions import (
    InvalidIndexTypeError,
    NotLeaderError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
)

logger = logging.getLogger(__name__)


async def handle_resource_not_found(request: Request, exc: ResourceNotFoundError) -> JSONResponse:
    """Convert ResourceNotFoundError to 404 response."""
    logger.warning(f"Resource not found: {exc}")
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={
            "detail": {
                "error": "resource_not_found",
                "message": str(exc),
                "resource_type": exc.resource_type,
                "resource_id": exc.resource_id,
            }
        },
    )


async def handle_resource_already_exists(
    request: Request, exc: ResourceAlreadyExistsError
) -> JSONResponse:
    """Convert ResourceAlreadyExistsError to 409 response."""
    logger.warning(f"Resource already exists: {exc}")
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": {
                "error": "resource_already_exists",
                "message": str(exc),
                "resource_type": exc.resource_type,
                "identifier": exc.identifier,
            }
        },
    )


async def handle_validation_error(request: Request, exc: ValidationError) -> JSONResponse:
    """Convert ValidationError to 400 response."""
    logger.warning(f"Validation error: {exc}")
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": {"error": "validation_error", "message": str(exc), "field": exc.field}},
    )


async def handle_invalid_index_type(request: Request, exc: InvalidIndexTypeError) -> JSONResponse:
    """Convert InvalidIndexTypeError to 400 response."""
    logger.warning(f"Invalid index type: {exc}")
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "detail": {
                "error": "invalid_index_type",
                "message": str(exc),
                "valid_types": exc.valid_types,
            }
        },
    )


async def handle_not_leader_error(request: Request, exc: NotLeaderError) -> JSONResponse:
    """Convert NotLeaderError to 503 response with leader information.

    This tells clients that this node is not the leader and they should
    retry the request on the leader node.
    """
    logger.info(f"Write attempted on non-leader node: {exc}")

    response_content = {
        "detail": {
            "error": "not_leader",
            "message": str(exc),
            "retry": "Please retry this write operation on the leader node",
        }
    }

    # Include current_leader in response if known
    if exc.current_leader:
        response_content["detail"]["current_leader"] = exc.current_leader

    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=response_content,
    )
