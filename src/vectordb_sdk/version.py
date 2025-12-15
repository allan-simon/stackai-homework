"""
Centralized version management for all services.

Reads version information from environment variables set by Docker build args.
Falls back to 'dev' for local development.
"""

import os


def get_version() -> str:
    """
    Get the application version from environment variable.

    Returns 'dev' if not set (local development).
    """
    return os.environ.get("APP_VERSION", "dev")


def get_commit_hash() -> str:
    """
    Get the commit hash from environment variable.

    Returns 'unknown' if not set.
    """
    return os.environ.get("APP_VCS_REF", "unknown")


# Module-level constants for easy import
__version__ = get_version()
__commit__ = get_commit_hash()
