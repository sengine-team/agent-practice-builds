#!/usr/bin/env python3
"""Reclaim stale scratch and temp directories from optional host.toml settings."""

from __future__ import annotations

import os
import shutil
import stat
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from . import clean_scratch_config as _config
    from . import clean_scratch_locks as _locks
    from . import clean_scratch_mounts as _mounts
    from . import clean_scratch_policy as _policy
    from . import clean_scratch_procfs as _proc
    from . import clean_scratch_tmp as _tmp
    from .clean_scratch_cli import HELP, emit, parse_args
    from .clean_scratch_cli import Report as Report
    from .clean_scratch_config import Layout
    from .clean_scratch_mounts import Tree
    from .clean_scratch_procfs import process_paths_in_use
else:
    import clean_scratch_config as _config
    import clean_scratch_locks as _locks
    import clean_scratch_mounts as _mounts
    import clean_scratch_policy as _policy
    import clean_scratch_procfs as _proc
    import clean_scratch_tmp as _tmp
    from clean_scratch_cli import HELP, emit, parse_args
    from clean_scratch_cli import Report as Report
    from clean_scratch_config import Layout
    from clean_scratch_mounts import Tree
    from clean_scratch_procfs import process_paths_in_use

if TYPE_CHECKING:
    from collections.abc import Callable

PRESSURE_MIN_IDLE_SECONDS = 3600.0
OWNER_MARKER = ".build-scratch-owner"
MAX_OWNER_BYTES = 256


def tree_socket_live(tree: Tree) -> bool:
    """A live socket at any depth of a scanned tree; the child-level check sees only the top."""
    return any(_locks.socket_live(path) for path in tree.sockets)


def fs_usage(path: Path) -> tuple[float, float, int, int]:
    try:
        usage = os.statvfs(path)
    except (AttributeError, OSError) as exc:
        if isinstance(exc, AttributeError):
            disk = shutil.disk_usage(path)
            used_pct = 0.0 if disk.total == 0 else 100.0 * (disk.used / disk.total)
            return used_pct, 0.0, disk.total, 0
        raise _config.CleanError(f"cannot read filesystem usage for {path}: {exc}") from exc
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
        raise _config.CleanError("inode_watermark_pct needs filesystem inode counts")
    if total_bytes:
        byte_used = max(0.0, byte_used - (100.0 * reclaimed_bytes / total_bytes))
    if total_inodes:
        inode_used = max(0.0, inode_used - (100.0 * reclaimed_inodes / total_inodes))
    if byte_pct is not None and byte_used >= byte_pct:
        return True
    return inode_pct is not None and inode_used >= inode_pct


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
        raise _config.CleanError(f"cannot remove {path}: {exc}") from exc
    report.reclaimed_bytes += tree.size
    report.reclaimed_inodes += tree.inodes
    report.removed.append(str(path))
    return tree.size


def eligible_child(path: Path, report: Report, tree: Tree | None = None) -> int | None:
    try:
        missing = path.is_symlink() or not path.exists()
    except OSError:
        report.skipped.append({"path": str(path), "reason": "unreadable"})
        return None
    if missing:
        return None
    if not _proc.owned_by_user(path):
        report.skipped.append({"path": str(path), "reason": "not-owned"})
        return None
    if _proc.path_in_use(path, report.in_use):
        report.skipped.append({"path": str(path), "reason": "skipped-in-use"})
        return None
    if tree is not None and tree.cross_device:
        report.skipped.append({"path": str(path), "reason": "cross-device"})
        return None
    held: int | None = -1
    if path.is_dir():
        held = _locks.try_exclusive_lock(path)
        if held is None:
            report.skipped.append({"path": str(path), "reason": "active-lock"})
            return None
    reason = _proc.active_reason(path)
    if reason is None and tree is not None and tree_socket_live(tree):
        reason = "active-socket"
    if reason is not None:
        _locks.release_lock(held)
        report.skipped.append({"path": str(path), "reason": reason})
        return None
    return held


def list_children(root: Path) -> list[Path]:
    try:
        return list(root.iterdir())
    except OSError as exc:
        raise _config.CleanError(f"cannot list {root}: {exc}") from exc


def candidates(root: Path, layout: Layout, report: Report, mounts: frozenset[Path]) -> list[tuple[Path, Tree]]:
    temporary = root == _tmp.tmp_root()
    paths: list[Path] = []
    for child in list_children(root):
        if _policy.matches(child.name, layout.skip):
            report.skipped.append({"path": str(child), "reason": "excluded"})
        elif child in mounts:
            report.skipped.append({"path": str(child), "reason": "cross-device"})
        elif not temporary and _policy.shared_root(child, layout, _proc.owned_by_user) and not _tmp.overlaps_tmp(child):
            try:
                paths.extend(child.iterdir())
            except OSError:
                report.skipped.append({"path": str(child), "reason": "unreadable"})
        else:
            paths.append(child)
    found: list[tuple[Path, Tree]] = []
    for path in paths:
        tree = scan_candidate(path, layout, report, mounts, temporary=temporary)
        if tree is not None:
            found.append((path, tree))
    found.sort(key=lambda item: item[1].newest_ctime if temporary else item[1].newest)
    return found


def scan_candidate(
    path: Path, layout: Layout, report: Report, mounts: frozenset[Path], *, temporary: bool
) -> Tree | None:
    try:
        reason = None
        if layout.allow and not _policy.matches(path.name, layout.allow):
            reason = "not-allowed"
        elif temporary:
            reason = "cross-device" if any(m.is_relative_to(path) for m in mounts) else _tmp.candidate_reason(path)
        elif not path.is_symlink() and _tmp.overlaps_tmp(path):
            reason = "protected-temp-root"
        if reason is None:
            if path.is_symlink():
                return None
            return _mounts.scan(path, mounts, strict=True) if temporary else _mounts.scan(path, mounts)
    except (OSError, RuntimeError):
        reason = "unreadable"
    report.skipped.append({"path": str(path), "reason": reason})
    return None


Held = list[tuple[Path, Tree, int]]


def temp_mounts(*, optional: bool = False) -> frozenset[Path] | None:
    if optional and sys.platform != "linux":
        return frozenset()
    try:
        return _mounts.mount_points()
    except OSError:
        return None


def temp_liveness_reason(path: Path, tree: Tree) -> str | None:
    # A stream probe cannot rule out datagram or other namespace bindings.
    if tree.sockets:
        return "unverified-temp-socket"
    unreadable: list[str] = []
    in_use = process_paths_in_use(skip_own_handles=True, unreadable=unreadable, strict=True)
    if _proc.path_in_use(path, in_use):
        return "skipped-in-use"
    return "unreadable-processes" if unreadable else None


def verify_temp_snapshot(path: Path, previous: Tree, tree: Tree) -> str | None:
    if tree.cross_device:
        return "cross-device"
    if tree != previous:
        return "changed-temp-evidence"
    if time.time() - tree.newest_ctime < _tmp.MIN_IDLE:
        return "temp-ctime-too-recent"
    return _tmp.remote_reason(path, tree.repositories) or _tmp.provenance_reason(path) or temp_liveness_reason(path, tree)


def refresh_temp(path: Path, previous: Tree, held: int) -> tuple[str | None, Tree]:
    """Refresh deletion evidence while the caller holds the candidate lock."""
    try:
        mounts = temp_mounts()
        if mounts is None:
            return "unreadable-mounts", previous
        if any(m.is_relative_to(path) for m in mounts):
            return "cross-device", previous
        reason = _tmp.candidate_reason(path)
        if reason is not None:
            return reason, previous
        if held < 0 or not os.path.samestat(os.fstat(held), path.lstat()):
            return "unverified-temp-lock", previous
        tree = _mounts.scan(path, mounts, strict=True)
        reason = verify_temp_snapshot(path, previous, tree)
        if reason is not None:
            return reason, tree
        final = temp_mounts()
        if final is None:
            return "unreadable-mounts", tree
        if final != mounts or _mounts.scan(path, final, strict=True) != tree or not os.path.samestat(os.fstat(held), path.lstat()):
            return "changed-temp-evidence", tree
        return _tmp.provenance_reason(path), tree
    except (OSError, RuntimeError):
        return "unreadable-temp-evidence", previous


def remove_held(path: Path, tree: Tree, held: int, report: Report, *, temporary: bool = False) -> int:
    try:
        if temporary:
            reason, tree = refresh_temp(path, tree, held)
        else:
            reason = "protected-temp-root" if _tmp.overlaps_tmp(path) else None
            if not reason and sys.platform == "linux":
                mounts = temp_mounts()
                if mounts is None:
                    reason = "unreadable-mounts"
                elif any(m.is_relative_to(path) for m in mounts):
                    reason = "cross-device"
            if not reason and not report.dry_run and _proc.path_in_use(path, process_paths_in_use(skip_own_handles=True)):
                reason = "skipped-in-use"
        if reason is not None:
            report.skipped.append({"path": str(path), "reason": reason})
            return 0
        return remove_path(path, tree, report)
    finally:
        _locks.release_lock(held)


def age_pass(found: list[tuple[Path, Tree]], max_age: float, pressure: bool, report: Report, remaining: Held, *, temporary: bool = False) -> int:
    """Remove children idle past max_age; keep the locks of idle ones that pressure may evict."""
    freed = 0
    now = time.time()
    for child, tree in found:
        idle = now - (tree.newest_ctime if temporary else tree.newest)
        if temporary and idle < _tmp.MIN_IDLE:
            report.skipped.append({"path": str(child), "reason": "temp-ctime-too-recent"})
            continue
        if idle < max_age and (not pressure or idle < PRESSURE_MIN_IDLE_SECONDS):
            continue
        held = eligible_child(child, report, tree)
        if held is None:
            continue
        if idle >= max_age:
            freed += remove_held(child, tree, held, report, temporary=temporary)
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
    temporary = root == _tmp.tmp_root()
    layout = layout or Layout()
    if temporary and not report.dry_run and not layout.allow:
        raise _config.CleanError("refusing broad --apply on /tmp without an explicit allow-list (--allow or fast_tmp.allow)")
    mounts = temp_mounts(optional=not temporary)
    if mounts is None:
        report.skipped.append({"path": str(root), "reason": "unreadable-mounts"})
        return
    if _locks.flock_busy(root):
        report.skipped.append({"path": str(root), "reason": "active-lock"})
        return
    found = candidates(root, layout, report, mounts)
    held_bytes = sum(tree.size for _path, tree in found)
    remaining: Held = []
    try:
        held_bytes -= age_pass(found, max_age, still_over is not None, report, remaining, temporary=temporary)
        while remaining and still_over is not None and still_over(held_bytes):
            child, tree, held = remaining.pop(0)
            held_bytes -= remove_held(child, tree, held, report, temporary=temporary)
    finally:
        for _child, _tree, held in remaining:
            _locks.release_lock(held)


def validate_root(path: Path | None, *, disk: bool) -> None:
    if _tmp.invalid_root(path, disk=disk):
        name = "disk_scratch.path" if disk else "fast_tmp.path"
        raise _config.CleanError(f"{name} must not resolve inside /tmp (disk scratch also excludes /tmp itself)")


def clean_disk(settings: _config.DiskScratch, report: Report) -> None:
    root = settings.path
    if root is None:
        return
    validate_root(root, disk=True)
    limit = settings.max_size_gb

    def still_over(held_bytes: int) -> bool:
        return limit is not None and held_bytes > limit * (1024**3)

    clean_root(root, settings.max_age_days * 86400, still_over if limit is not None else None, report)


def clean_fast(settings: _config.FastTmp, report: Report, allow_override: tuple[str, ...] = ()) -> None:
    root = settings.path
    if root is None:
        return
    allow = _policy.validate_allow(allow_override, "--allow") if allow_override else settings.layout.allow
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


def owner_marker_matches(path: Path, owner: str) -> bool:
    try:
        if not stat.S_ISDIR(path.lstat().st_mode) or not _proc.owned_by_user(path):
            return False
        marker = path / OWNER_MARKER
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OWNER_BYTES:
            return False
        return marker.read_text(encoding="utf-8").rstrip("\n") == owner
    except (OSError, UnicodeError):
        return False


def owner_roots(settings: _config.Settings) -> list[Path]:
    return list(dict.fromkeys(p for p in (settings.fast_tmp.path, settings.disk_scratch.path) if p is not None))


def owner_tree(child: Path, mounts: frozenset[Path], report: Report) -> Tree | None:
    if _proc.path_in_use(child, report.in_use):
        reason = "skipped-in-use"
    else:
        try:
            tree = _mounts.scan(child, mounts)
        except OSError:
            reason = "unreadable"
        else:
            if not tree.cross_device and not tree_socket_live(tree):
                return tree
            reason = "cross-device" if tree.cross_device else "active-socket"
    report.skipped.append({"path": str(child), "reason": reason})
    return None


def clean_owner(settings: _config.Settings, owner: str, report: Report) -> None:
    """Remove this owner's marked runs at any age once each is locked and no process uses it.

    Locks are taken before the procfs snapshot, so a build cannot open the run in between.
    """
    mounts = temp_mounts(optional=True)
    if mounts is None:
        report.skipped.extend({"path": str(root), "reason": "unreadable-mounts"} for root in owner_roots(settings))
        return
    held: Held = []
    try:
        for root in owner_roots(settings):
            if _locks.flock_busy(root):
                continue
            for child in list_children(root):
                if child in mounts:
                    report.skipped.append({"path": str(child), "reason": "cross-device"})
                    continue
                if _tmp.overlaps_tmp(child):
                    report.skipped.append({"path": str(child), "reason": "protected-temp-root"})
                    continue
                if not owner_marker_matches(child, owner):
                    continue
                fd = eligible_child(child, report)
                if fd is not None:
                    held.append((child, Tree(0.0, 0, 0), fd))
        report.in_use = process_paths_in_use(skip_own_handles=True, unreadable=report.unreadable_processes)
        while held:
            child, _tree, fd = held[0]
            tree = owner_tree(child, mounts, report)
            held.pop(0)
            if tree is None:
                _locks.release_lock(fd)
                continue
            try:
                remove_held(child, tree, fd, report)
            except _config.CleanError:
                report.skipped.append({"path": str(child), "reason": "remove-failed"})
    finally:
        for _child, _tree, fd in held:
            _locks.release_lock(fd)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.help:
        print(HELP, end="")
        return 0
    try:
        settings = _config.load_settings(_config.config_file(args.config))
        validate_root(settings.fast_tmp.path, disk=False)
        validate_root(settings.disk_scratch.path, disk=True)
        owner: str | None = args.owner
        if owner is not None:
            report = Report(dry_run=not args.apply)
            clean_owner(settings, owner, report)
        else:
            report = Report(dry_run=not args.apply)
            report.in_use = process_paths_in_use(unreadable=report.unreadable_processes)
            clean_fast(settings.fast_tmp, report, tuple(args.allow))
            clean_disk(settings.disk_scratch, report)
    except (_config.CleanError, OSError) as exc:
        print(f"clean-scratch: {exc}", file=sys.stderr)
        return 1
    emit(report, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
