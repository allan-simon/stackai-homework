"""
Temporal activities for document ingestion workflow

Activities are the individual steps in the workflow that perform actual work.
They can be retried, have timeouts, and are idempotent where possible.
"""

import logging
import os
import tempfile
import zipfile
from dataclasses import dataclass
from typing import List

from temporalio import activity

logger = logging.getLogger(__name__)

# Zip bomb protection limits
MAX_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024  # 1 GB max uncompressed
MAX_COMPRESSION_RATIO = 100  # Max 100:1 compression ratio
MAX_FILES = 10000  # Max 10k files in archive
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB per file


@dataclass
class ZipBombException(Exception):
    """Raised when a potential zip bomb is detected"""

    message: str


@dataclass
class UnzipResult:
    """Result from unzipping a file"""

    extract_dir: str
    file_count: int
    total_size: int
    files: List[str]


def check_zip_safety(zip_path: str) -> None:
    """
    Check if a ZIP file is safe to extract (not a zip bomb).

    Performs multiple safety checks:
    1. Total uncompressed size
    2. Compression ratio
    3. Number of files
    4. Individual file sizes

    Args:
        zip_path: Path to ZIP file

    Raises:
        ZipBombException: If the file appears to be a zip bomb
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zip_file:
            # Check 1: Count files
            file_count = len(zip_file.namelist())
            if file_count > MAX_FILES:
                raise ZipBombException(
                    f"ZIP contains too many files: {file_count} (max {MAX_FILES})"
                )

            # Check 2: Calculate total uncompressed size and compression ratio
            total_uncompressed = 0
            total_compressed = 0

            for info in zip_file.infolist():
                # Skip directories
                if info.is_dir():
                    continue

                total_uncompressed += info.file_size
                total_compressed += info.compress_size

                # Check individual file size
                if info.file_size > MAX_FILE_SIZE:
                    raise ZipBombException(
                        f"File too large: {info.filename} "
                        f"({info.file_size / 1024 / 1024:.1f} MB, max {MAX_FILE_SIZE / 1024 / 1024:.0f} MB)"
                    )

            # Check total uncompressed size
            if total_uncompressed > MAX_UNCOMPRESSED_SIZE:
                raise ZipBombException(
                    f"ZIP uncompressed size too large: "
                    f"{total_uncompressed / 1024 / 1024:.1f} MB "
                    f"(max {MAX_UNCOMPRESSED_SIZE / 1024 / 1024:.0f} MB)"
                )

            # Check compression ratio
            if total_compressed > 0:
                compression_ratio = total_uncompressed / total_compressed
                if compression_ratio > MAX_COMPRESSION_RATIO:
                    raise ZipBombException(
                        f"Suspicious compression ratio: {compression_ratio:.1f}:1 "
                        f"(max {MAX_COMPRESSION_RATIO}:1) - possible zip bomb"
                    )

            logger.info(
                f"ZIP safety check passed: {file_count} files, "
                f"{total_uncompressed / 1024 / 1024:.1f} MB uncompressed, "
                f"compression ratio {compression_ratio:.1f}:1"
            )

    except zipfile.BadZipFile as e:
        raise ZipBombException(f"Invalid ZIP file: {e}")


@activity.defn(name="unzip_file")
async def unzip_file(file_path: str) -> UnzipResult:
    """
    Extract a ZIP file with zip bomb protection.

    This activity:
    1. Validates the ZIP file is safe (no zip bombs)
    2. Extracts to a temporary directory
    3. Returns information about extracted files

    Args:
        file_path: Path to the ZIP file to extract

    Returns:
        UnzipResult with extraction details

    Raises:
        ZipBombException: If the file appears to be a zip bomb
    """
    activity.logger.info(f"Extracting ZIP file: {file_path}")

    # Step 1: Safety checks
    try:
        check_zip_safety(file_path)
    except ZipBombException as e:
        activity.logger.error(f"Zip bomb detected: {e.message}")
        raise

    # Step 2: Extract to temporary directory
    extract_dir = tempfile.mkdtemp(prefix="ingestion_")
    activity.logger.info(f"Extracting to: {extract_dir}")

    try:
        with zipfile.ZipFile(file_path, "r") as zip_file:
            zip_file.extractall(extract_dir)

        # Step 3: Collect file information
        extracted_files = []
        total_size = 0

        for root, dirs, files in os.walk(extract_dir):
            for file in files:
                file_path_abs = os.path.join(root, file)
                file_size = os.path.getsize(file_path_abs)
                total_size += file_size
                # Store relative path from extract_dir
                rel_path = os.path.relpath(file_path_abs, extract_dir)
                extracted_files.append(rel_path)

        result = UnzipResult(
            extract_dir=extract_dir,
            file_count=len(extracted_files),
            total_size=total_size,
            files=extracted_files,
        )

        activity.logger.info(
            f"Extraction complete: {result.file_count} files, "
            f"{result.total_size / 1024 / 1024:.1f} MB"
        )

        return result

    except Exception as e:
        # Clean up on failure
        import shutil

        shutil.rmtree(extract_dir, ignore_errors=True)
        activity.logger.error(f"Extraction failed: {e}")
        raise
