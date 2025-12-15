"""
Abstract base class for file storage backends.
"""

from abc import ABC, abstractmethod
from pathlib import Path


class StorageBackend(ABC):
    """Abstract interface for file storage operations."""

    @abstractmethod
    def save_file(self, file_content: bytes, file_key: str) -> str:
        """
        Save file content to storage.

        Args:
            file_content: Binary content of the file
            file_key: Unique identifier for the file (e.g., "abc-123.zip")

        Returns:
            Storage identifier (key or path) for the saved file
        """
        pass

    @abstractmethod
    def get_file(self, file_key: str) -> Path:
        """
        Retrieve file from storage and return local path.

        For local storage, this returns the existing path.
        For remote storage (S3), this downloads to a temp location.

        Args:
            file_key: Unique identifier for the file

        Returns:
            Path to local file that can be read

        Raises:
            FileNotFoundError: If file doesn't exist in storage
        """
        pass

    @abstractmethod
    def delete_file(self, file_key: str) -> None:
        """
        Delete file from storage.

        Args:
            file_key: Unique identifier for the file

        Raises:
            FileNotFoundError: If file doesn't exist in storage
        """
        pass

    @abstractmethod
    def exists(self, file_key: str) -> bool:
        """
        Check if file exists in storage.

        Args:
            file_key: Unique identifier for the file

        Returns:
            True if file exists, False otherwise
        """
        pass
