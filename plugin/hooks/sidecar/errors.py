"""The error every sidecar step raises."""

from __future__ import annotations


class SidecarError(Exception):
    """Raised when a configured sidecar path or APP_ROOT is invalid or unreadable."""
