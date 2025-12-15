"""
AWS S3 storage backend.

Uses boto3 to store and retrieve files from S3. Suitable for
production deployments on AWS with multiple worker nodes.
"""

import tempfile
from pathlib import Path
from typing import Optional

from .base import StorageBackend


class S3Storage(StorageBackend):
    """AWS S3 storage implementation."""

    def __init__(
        self,
        bucket_name: str,
        prefix: str = "uploads/",
        endpoint_url: Optional[str] = None,
    ):
        """
        Initialize S3 storage.

        Args:
            bucket_name: S3 bucket name
            prefix: Key prefix for all uploads (default: "uploads/")
            endpoint_url: Optional custom endpoint URL (for MinIO or S3-compatible services)
        """
        try:
            import boto3
            from botocore.exceptions import ClientError
        except ImportError:
            raise ImportError("boto3 is required for S3 storage. Install with: pip install boto3")

        self.bucket_name = bucket_name
        self.prefix = prefix

        # Support custom endpoints for MinIO or S3-compatible services
        if endpoint_url:
            self.s3_client = boto3.client("s3", endpoint_url=endpoint_url)
        else:
            self.s3_client = boto3.client("s3")

        self.ClientError = ClientError

    def _get_s3_key(self, file_key: str) -> str:
        """Get full S3 key with prefix."""
        return f"{self.prefix}{file_key}"

    def save_file(self, file_content: bytes, file_key: str) -> str:
        """
        Upload file to S3.

        Args:
            file_content: Binary content of the file
            file_key: Filename (e.g., "abc-123.zip")

        Returns:
            File key (same as input)

        Raises:
            Exception: If upload fails
        """
        s3_key = self._get_s3_key(file_key)
        try:
            self.s3_client.put_object(
                Bucket=self.bucket_name,
                Key=s3_key,
                Body=file_content,
            )
            return file_key
        except self.ClientError as e:
            raise Exception(f"Failed to upload to S3: {e}")

    def get_file(self, file_key: str) -> Path:
        """
        Download file from S3 to local temp directory.

        Args:
            file_key: Filename

        Returns:
            Path to downloaded local file

        Raises:
            FileNotFoundError: If file doesn't exist in S3
        """
        s3_key = self._get_s3_key(file_key)

        # Create temp file
        temp_dir = Path(tempfile.mkdtemp(prefix="s3_download_"))
        local_path = temp_dir / file_key

        try:
            self.s3_client.download_file(
                Bucket=self.bucket_name,
                Key=s3_key,
                Filename=str(local_path),
            )
            return local_path
        except self.ClientError as e:
            if e.response["Error"]["Code"] == "404":
                raise FileNotFoundError(f"File not found in S3: {file_key}")
            raise Exception(f"Failed to download from S3: {e}")

    def delete_file(self, file_key: str) -> None:
        """
        Delete file from S3.

        Args:
            file_key: Filename

        Raises:
            FileNotFoundError: If file doesn't exist
        """
        s3_key = self._get_s3_key(file_key)

        # Check if exists first
        if not self.exists(file_key):
            raise FileNotFoundError(f"File not found in S3: {file_key}")

        try:
            self.s3_client.delete_object(
                Bucket=self.bucket_name,
                Key=s3_key,
            )
        except self.ClientError as e:
            raise Exception(f"Failed to delete from S3: {e}")

    def exists(self, file_key: str) -> bool:
        """
        Check if file exists in S3.

        Args:
            file_key: Filename

        Returns:
            True if file exists
        """
        s3_key = self._get_s3_key(file_key)
        try:
            self.s3_client.head_object(
                Bucket=self.bucket_name,
                Key=s3_key,
            )
            return True
        except self.ClientError as e:
            if e.response["Error"]["Code"] == "404":
                return False
            raise Exception(f"Failed to check S3 object: {e}")
