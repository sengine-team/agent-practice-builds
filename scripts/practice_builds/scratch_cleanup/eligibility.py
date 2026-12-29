"""Decide whether a child may be removed, and lock it if so."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .activity import active_reason
from .locks import release_lock, socket_live, try_exclusive_lock
from .procfs import owned_by_user, path_in_use

if TYPE_CHECKING:
    from pathlib import Path

    from .cli import Report
    from .mounts import Tree


def tree_socket_live(tree: Tree) -> bool:
    """A live socket at any depth of a scanned tree; the child-level check sees only the top."""
    return any(socket_live(path) for path in tree.sockets)


def refusal(path: Path, report: Report, tree: Tree | None) -> str | None:
    """Why an unlocked child must stay, from its owner, its users and its filesystem."""
    if not owned_by_user(path):
        return "not-owned"
    if path_in_use(path, report.in_use):
        return "skipped-in-use"
    return "cross-device" if tree is not None and tree.cross_device else None


def still_active(path: Path, tree: Tree | None) -> str | None:
    """Why a locked child must stay: a PID file, lock or live socket at any scanned depth."""
    reason = active_reason(path)
    if reason is None and tree is not None and tree_socket_live(tree):
        return "active-socket"
    return reason


def eligible_child(path: Path, report: Report, tree: Tree | None = None) -> int | None:
    """Lock a child that may be removed and return the lock's fd, -1 for a plain file, or None to keep it."""
    held: int | None = -1
    try:
        if path.is_symlink() or not path.exists():
            return None
    except OSError:
        reason = "unreadable"
    else:
        reason = refusal(path, report, tree)
    if reason is None and path.is_dir():
        held = try_exclusive_lock(path)
        reason = "active-lock" if held is None else None
    if reason is None:
        reason = still_active(path, tree)
        if reason is not None:
            release_lock(held)
    if reason is not None:
        report.skipped.append({"path": str(path), "reason": reason})
        return None
    return held
