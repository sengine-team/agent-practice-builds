"""Remove the runs one dispatch, pane or session marked as its own."""

from __future__ import annotations

import stat
from typing import TYPE_CHECKING

from .candidates import list_children
from .eligibility import eligible_child, tree_socket_live
from .locks import flock_busy, release_lock
from .mounts import Tree, scan
from .policy import CleanError
from .procfs import owned_by_user, path_in_use, process_paths_in_use
from .removal import remove_held, temp_mounts
from .tmp import overlaps_tmp

if TYPE_CHECKING:
    from pathlib import Path

    from .cli import Report
    from .config import Settings
    from .removal import Held

OWNER_MARKER = ".build-scratch-owner"
MAX_OWNER_BYTES = 256


def owner_marker_matches(path: Path, owner: str) -> bool:
    try:
        if not stat.S_ISDIR(path.lstat().st_mode) or not owned_by_user(path):
            return False
        marker = path / OWNER_MARKER
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OWNER_BYTES:
            return False
        return marker.read_text(encoding="utf-8").rstrip("\n") == owner
    except (OSError, UnicodeError):
        return False


def owner_roots(settings: Settings) -> list[Path]:
    return list(dict.fromkeys(p for p in (settings.fast_tmp.path, settings.disk_scratch.path) if p is not None))


def owner_tree(child: Path, mounts: frozenset[Path], report: Report) -> Tree | None:
    if path_in_use(child, report.in_use):
        reason = "skipped-in-use"
    else:
        try:
            tree = scan(child, mounts)
        except OSError:
            reason = "unreadable"
        else:
            if not tree.cross_device and not tree_socket_live(tree):
                return tree
            reason = "cross-device" if tree.cross_device else "active-socket"
    report.skipped.append({"path": str(child), "reason": reason})
    return None


def lock_owned_runs(root: Path, owner: str, mounts: frozenset[Path], report: Report, held: Held) -> None:
    """Lock this owner's marked children of root and add them to held."""
    for child in list_children(root):
        if child in mounts:
            report.skipped.append({"path": str(child), "reason": "cross-device"})
        elif overlaps_tmp(child):
            report.skipped.append({"path": str(child), "reason": "protected-temp-root"})
        elif owner_marker_matches(child, owner):
            fd = eligible_child(child, report)
            if fd is not None:
                held.append((child, Tree(0.0, 0, 0), fd))


def remove_owned_run(child: Path, tree: Tree | None, fd: int, report: Report) -> None:
    """Remove one locked and scanned run; one that must stay only loses its lock."""
    if tree is None:
        release_lock(fd)
        return
    try:
        remove_held(child, tree, fd, report)
    except CleanError:
        report.skipped.append({"path": str(child), "reason": "remove-failed"})


def clean_owner(settings: Settings, owner: str, report: Report) -> None:
    """Remove this owner's marked runs at any age once each is locked and no process uses it.

    Locks are taken before the procfs snapshot, so a build cannot open the run in between.
    """
    mounts = temp_mounts(optional=True)
    if mounts is None:
        report.skipped.extend({"path": str(root), "reason": "unreadable-mounts"} for root in owner_roots(settings))
        return
    held: Held = []
    roots = owner_roots(settings)
    try:
        for root in roots:
            if not flock_busy(root):
                lock_owned_runs(root, owner, mounts, report, held)
        report.in_use = process_paths_in_use(skip_own_handles=True, unreadable=report.unreadable_processes, roots=roots)
        report.procfs_scanned = True
        while held:
            child, _tree, fd = held[0]
            tree = owner_tree(child, mounts, report)
            held.pop(0)
            remove_owned_run(child, tree, fd, report)
    finally:
        for _child, _tree, fd in held:
            release_lock(fd)
