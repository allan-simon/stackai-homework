"""
Local filesystem storage backend.

Uses /tmp directory for file storage. Suitable for development
and single-node deployments.
"""

import tempfile
from pathlib import Path

from .base import StorageBackend


class LocalStorage(StorageBackend):
    """Local filesystem storage implementation."""

    def __init__(self, base_dir: str = "ingestion_uploads"):
        """
        Initialize local storage.

        Args:
            base_dir: Directory name under system temp directory
        """
        self.base_path = Path(tempfile.gettempdir()) / base_dir
        self.base_path.mkdir(exist_ok=True)

    def save_file(self, file_content: bytes, file_key: str) -> str:
        """
        Save file to local filesystem.

        Args:
            file_content: Binary content of the file
            file_key: Filename (e.g., "abc-123.zip")

        Returns:
            File key (same as input)
        """
        file_path = self.base_path / file_key
        with open(file_path, "wb") as f:
            f.write(file_content)
        return file_key

    def get_file(self, file_key: str) -> Path:
        """
        Get path to local file.

        Args:
            file_key: Filename

        Returns:
            Path to the file

        Raises:
            FileNotFoundError: If file doesn't exist
        """
        file_path = self.base_path / file_key
        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {file_key}")
        return file_path

    def delete_file(self, file_key: str) -> None:
        """
        Delete file from local filesystem.

        Args:
            file_key: Filename

        Raises:
            FileNotFoundError: If file doesn't exist
        """
        file_path = self.base_path / file_key
        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {file_key}")
        file_path.unlink()

    def exists(self, file_key: str) -> bool:
        """
        Check if file exists.

        Args:
            file_key: Filename

        Returns:
            True if file exists
        """
        file_path = self.base_path / file_key
        return file_path.exists()
