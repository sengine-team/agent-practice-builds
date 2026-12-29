"""Answer whether a lock, PID file or socket shows that a scratch path is still active."""

from __future__ import annotations

import stat
from typing import TYPE_CHECKING

from .locks import lock_files, lock_name, lock_reason, socket_live

if TYPE_CHECKING:
    from pathlib import Path


def dir_socket_reason(path: Path) -> str | None:
    try:
        children = list(path.iterdir())
    except OSError:
        return "unreadable"
    for child in children:
        try:
            child_mode = child.lstat().st_mode
        except OSError:
            continue
        if stat.S_ISSOCK(child_mode) and socket_live(child):
            return "active-socket"
    return None


def dir_active_reason(path: Path) -> str | None:
    for lock in lock_files(path):
        reason = lock_reason(lock, check_lock=True)
        if reason is not None:
            return reason
    return dir_socket_reason(path)


def active_reason(path: Path) -> str | None:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return "unreadable"
    if stat.S_ISSOCK(mode):
        return "active-socket" if socket_live(path) else None
    if stat.S_ISDIR(mode):
        return dir_active_reason(path)
    if lock_name(path.name):
        return lock_reason(path, check_lock=True)
    return None
