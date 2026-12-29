"""Measure how full a filesystem is."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

from .policy import CleanError

if TYPE_CHECKING:
    from pathlib import Path


def fs_usage(path: Path) -> tuple[float, float, int, int]:
    try:
        usage = os.statvfs(path)
    except (AttributeError, OSError) as exc:
        if isinstance(exc, AttributeError):
            disk = shutil.disk_usage(path)
            used_pct = 0.0 if disk.total == 0 else 100.0 * (disk.used / disk.total)
            return used_pct, 0.0, disk.total, 0
        raise CleanError(f"cannot read filesystem usage for {path}: {exc}") from exc
    byte_used = 0.0 if usage.f_blocks == 0 else 100.0 * (1 - (usage.f_bavail / usage.f_blocks))
    inode_used = 0.0 if usage.f_files == 0 else 100.0 * (1 - (usage.f_favail / usage.f_files))
    total_bytes = usage.f_blocks * usage.f_frsize
    return byte_used, inode_used, total_bytes, usage.f_files


def fs_pressure(
    path: Path,
    byte_pct: float | None,
    inode_pct: float | None,
    reclaimed_bytes: int = 0,
    reclaimed_inodes: int = 0,
) -> bool:
    if byte_pct is None and inode_pct is None:
        return False
    byte_used, inode_used, total_bytes, total_inodes = fs_usage(path)
    if inode_pct is not None and total_inodes == 0:
        raise CleanError("inode_watermark_pct needs filesystem inode counts")
    if total_bytes:
        byte_used = max(0.0, byte_used - (100.0 * reclaimed_bytes / total_bytes))
    if total_inodes:
        inode_used = max(0.0, inode_used - (100.0 * reclaimed_inodes / total_inodes))
    if byte_pct is not None and byte_used >= byte_pct:
        return True
    return inode_pct is not None and inode_used >= inode_pct
