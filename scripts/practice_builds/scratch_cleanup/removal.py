"""Remove one scanned and locked child; the only code here that deletes."""

from __future__ import annotations

import os
import shutil
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .locks import release_lock
from .mount_table import mount_points
from .policy import CleanError
from .procfs import path_in_use, process_paths_in_use
from .tmp import overlaps_tmp

if TYPE_CHECKING:
    from .cli import Report
    from .mounts import Tree


def is_reparse_dir(path: Path) -> bool:
    if os.name != "nt":
        return False
    try:
        info = path.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
        return False
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(getattr(info, "st_file_attributes", 0) & flag)


def remove_path(path: Path, tree: Tree, report: Report) -> int:
    try:
        if not tree.writable or not os.access(path.parent, os.W_OK | os.X_OK):
            raise PermissionError
        if not report.dry_run:
            if is_reparse_dir(path):
                path.rmdir()
            elif path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
    except PermissionError:
        report.skipped.append({"path": str(path), "reason": "permission-denied"})
        return 0
    except OSError as exc:
        raise CleanError(f"cannot remove {path}: {exc}") from exc
    report.reclaimed_bytes += tree.size
    report.reclaimed_inodes += tree.inodes
    report.removed.append(str(path))
    return tree.size


Held = list[tuple[Path, "Tree", int]]


def temp_mounts(*, optional: bool = False) -> frozenset[Path] | None:
    if optional and sys.platform != "linux":
        return frozenset()
    try:
        return mount_points()
    except OSError:
        return None


def remove_held(path: Path, tree: Tree, held: int, report: Report) -> int:
    try:
        reason = "protected-temp-root" if overlaps_tmp(path) else None
        if not reason and sys.platform == "linux":
            mounts = temp_mounts()
            if mounts is None:
                reason = "unreadable-mounts"
            elif any(m.is_relative_to(path) for m in mounts):
                reason = "cross-device"
        if not reason and not report.dry_run and path_in_use(path, process_paths_in_use(skip_own_handles=True, roots=(path,))):
            reason = "skipped-in-use"
        if reason is not None:
            report.skipped.append({"path": str(path), "reason": reason})
            return 0
        return remove_path(path, tree, report)
    finally:
        release_lock(held)
