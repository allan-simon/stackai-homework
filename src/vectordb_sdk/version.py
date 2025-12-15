"""
Centralized version management for all services.

Reads version information from:
1. Environment variables (set by Docker build args in production/staging)
2. Git commands (for local development)
3. Defaults to 'dev' if neither available
"""

import os
import subprocess
from typing import Optional


def _run_git_command(args: list[str]) -> Optional[str]:
    """Run a git command and return the output, or None if it fails."""
    try:
        result = subprocess.run(
            ["git"] + args,
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None


def _get_git_commit_short() -> Optional[str]:
    """Get the short commit hash (7 characters) from git."""
    return _run_git_command(["rev-parse", "--short=7", "HEAD"])


def _get_git_tag() -> Optional[str]:
    """Get the current git tag if on a tagged commit."""
    tag = _run_git_command(["describe", "--tags", "--exact-match"])
    if tag:
        # Remove 'v' prefix if present (e.g., v1.0.0 -> 1.0.0)
        return tag.lstrip("v")
    return None


def _get_version_from_env() -> Optional[str]:
    """Get version from environment variable."""
    return os.environ.get("APP_VERSION")


def _get_vcs_ref_from_env() -> Optional[str]:
    """Get VCS ref (commit hash) from environment variable."""
    return os.environ.get("APP_VCS_REF")


def get_version() -> str:
    """
    Get the application version.

    Priority:
    1. APP_VERSION environment variable (set in Docker)
    2. Git tag (if on a tagged commit)
    3. 'dev-{short_commit}' (for local development)
    4. 'dev' (fallback)
    """
    # Try environment variable first (Docker/production)
    version = _get_version_from_env()
    if version and version != "dev":
        return version

    # Try git tag (for local development on tagged commit)
    git_tag = _get_git_tag()
    if git_tag:
        return git_tag

    # Try git commit hash (for local development)
    git_commit = _get_git_commit_short()
    if git_commit:
        return f"dev-{git_commit}"

    # Fallback
    return "dev"


def get_commit_hash() -> str:
    """
    Get the commit hash.

    Priority:
    1. APP_VCS_REF environment variable (set in Docker)
    2. Git commit hash (for local development)
    3. 'unknown' (fallback)
    """
    # Try environment variable first (Docker/production)
    vcs_ref = _get_vcs_ref_from_env()
    if vcs_ref and vcs_ref != "unknown":
        return vcs_ref

    # Try git (for local development)
    git_commit = _get_git_commit_short()
    if git_commit:
        return git_commit

    # Fallback
    return "unknown"


# Module-level constants for easy import
__version__ = get_version()
__commit__ = get_commit_hash()
