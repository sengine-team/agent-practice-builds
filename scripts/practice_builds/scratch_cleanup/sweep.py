"""Remove a root's children by age, then by size or disk pressure."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .candidates import candidates
from .eligibility import eligible_child
from .locks import flock_busy, release_lock
from .policy import CleanError, Layout, validate_allow
from .pressure import fs_pressure
from .procfs import process_paths_in_use
from .removal import remove_held, temp_mounts
from .tmp import invalid_root, is_tmp_root

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .cli import Report
    from .config import DiskScratch, FastTmp
    from .mounts import Tree
    from .removal import Held

PRESSURE_MIN_IDLE_SECONDS = 3600.0


def _ensure_procfs_snapshot(root: Path, found: list[tuple[Path, Tree]], max_age: float, pressure: bool, report: Report) -> None:
    if report.procfs_scanned:
        return
    now = time.time()
    if any(now - tree.newest >= max_age or (pressure and now - tree.newest >= PRESSURE_MIN_IDLE_SECONDS) for _p, tree in found):
        report.in_use.update(process_paths_in_use(unreadable=report.unreadable_processes, roots=report.scan_roots or (root,)))
        report.procfs_scanned = True


def age_pass(found: list[tuple[Path, Tree]], max_age: float, pressure: bool, report: Report, remaining: Held) -> int:
    """Remove children idle past max_age; keep the locks of idle ones that pressure may evict."""
    freed = 0
    now = time.time()
    for child, tree in found:
        idle = now - tree.newest
        if idle < max_age and (not pressure or idle < PRESSURE_MIN_IDLE_SECONDS):
            continue
        held = eligible_child(child, report, tree)
        if held is None:
            continue
        if idle >= max_age:
            freed += remove_held(child, tree, held, report)
        else:
            remaining.append((child, tree, held))
    return freed


def clean_root(
    root: Path,
    max_age: float,
    still_over: Callable[[int], bool] | None,
    report: Report,
    layout: Layout | None = None,
) -> None:
    """Age each child of root on its own; with still_over, then evict the oldest children idle an hour.

    still_over receives the bytes still held by the scanned children. The root itself is shared,
    so only its own flock protects it: locks, PIDs and sockets count only inside a child.
    """
    root = root.resolve()
    validate_root(root, disk=False)
    if is_tmp_root(root):
        report.skipped.append({"path": str(root), "reason": "protected-temp-root"})
        return
    layout = layout or Layout()
    mounts = temp_mounts(optional=True)
    if mounts is None:
        report.skipped.append({"path": str(root), "reason": "unreadable-mounts"})
        return
    if flock_busy(root):
        report.skipped.append({"path": str(root), "reason": "active-lock"})
        return
    # Without a size or watermark limit only age can remove a child, so one recent entry settles it.
    recent_after = float("inf") if still_over is not None else time.time() - max_age
    found = candidates(root, layout, report, mounts, recent_after)
    if not found:
        return
    pressure = still_over is not None
    _ensure_procfs_snapshot(root, found, max_age, pressure, report)
    held_bytes = sum(tree.size for _path, tree in found)
    remaining: Held = []
    try:
        held_bytes -= age_pass(found, max_age, pressure, report, remaining)
        while remaining and still_over is not None and still_over(held_bytes):
            child, tree, held = remaining.pop(0)
            held_bytes -= remove_held(child, tree, held, report)
    finally:
        for _child, _tree, held in remaining:
            release_lock(held)


def validate_root(path: Path | None, *, disk: bool) -> None:
    if invalid_root(path, disk=disk):
        name = "disk_scratch.path" if disk else "fast_tmp.path"
        raise CleanError(f"{name} must not resolve inside /tmp (disk scratch also excludes /tmp itself)")


def clean_disk(settings: DiskScratch, report: Report) -> None:
    root = settings.path
    if root is None:
        return
    validate_root(root, disk=True)
    limit = settings.max_size_gb

    def still_over(held_bytes: int) -> bool:
        return limit is not None and held_bytes > limit * (1024**3)

    clean_root(root, settings.max_age_days * 86400, still_over if limit is not None else None, report)


def clean_fast(settings: FastTmp, report: Report, allow_override: tuple[str, ...] = ()) -> None:
    root = settings.path
    if root is None:
        return
    allow = validate_allow(allow_override, "--allow") if allow_override else settings.layout.allow
    layout = Layout(settings.layout.skip, settings.layout.descend, allow)

    def still_over(_held_bytes: int) -> bool:
        return fs_pressure(
            root,
            settings.byte_watermark_pct,
            settings.inode_watermark_pct,
            report.reclaimed_bytes if report.dry_run else 0,
            report.reclaimed_inodes if report.dry_run else 0,
        )

    pressure = settings.byte_watermark_pct is not None or settings.inode_watermark_pct is not None
    clean_root(root, settings.max_age_hours * 3600, still_over if pressure else None, report, layout)
