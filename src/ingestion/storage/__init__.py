"""
Storage abstraction layer for file uploads.

Provides a unified interface for storing and retrieving files,
with implementations for local filesystem and AWS S3.

Usage:
    storage = get_storage()
    storage.save_file(content, "my-file.zip")
    local_path = storage.get_file("my-file.zip")
    storage.delete_file("my-file.zip")

Configuration:
    - If AWS_S3_BUCKET environment variable is set, uses S3 storage
    - Otherwise, uses local filesystem storage
"""

import os

from .base import StorageBackend
from .local import LocalStorage
from .s3 import S3Storage

__all__ = ["StorageBackend", "LocalStorage", "S3Storage", "get_storage"]


def get_storage(base_dir: str = "ingestion_uploads") -> StorageBackend:
    """
    Get storage backend based on environment configuration.

    Auto-detects storage type:
    - If AWS_S3_BUCKET is set → S3Storage
    - Otherwise → LocalStorage

    Args:
        base_dir: Base directory name for local storage (ignored for S3)

    Returns:
        Configured storage backend

    Environment Variables:
        AWS_S3_BUCKET: S3 bucket name (if using S3)
        AWS_S3_PREFIX: Optional S3 key prefix (default: "uploads/")
        AWS_ENDPOINT_URL: Optional custom endpoint URL (for MinIO, default: None)
    """
    s3_bucket = os.getenv("AWS_S3_BUCKET")

    if s3_bucket:
        # Use S3 storage for production (or MinIO for local testing)
        s3_prefix = os.getenv("AWS_S3_PREFIX", "uploads/")
        endpoint_url = os.getenv("AWS_ENDPOINT_URL")  # For MinIO: http://localhost:9000
        return S3Storage(
            bucket_name=s3_bucket,
            prefix=s3_prefix,
            endpoint_url=endpoint_url,
        )
    else:
        # Use local storage for development
        return LocalStorage(base_dir=base_dir)
