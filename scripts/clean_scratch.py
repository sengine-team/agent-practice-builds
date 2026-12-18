#!/usr/bin/env python3
"""Reclaim stale scratch and temp directories from optional host.toml settings."""

from __future__ import annotations

import argparse
import errno
import fnmatch
import json
import os
import re
import shutil
import socket
import stat
import sys
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

PID_NAMES = frozenset({"lock", ".lock", "pid", ".pid"})
MAX_PID_FILE_BYTES = 64
MAX_WINDOWS_PID = 0xFFFFFFFF
DEFAULT_FAST_AGE_HOURS = 24.0
DEFAULT_DISK_AGE_DAYS = 7.0
PRESSURE_MIN_IDLE_SECONDS = 3600.0
DEFAULT_FAST_SKIP = ("agent-ops",)
DEFAULT_FAST_DESCEND = ("pytest-of-*", "aoci", "apd-ci")
OWNER_MARKER = ".build-scratch-owner"
OWNER_RE = re.compile(r"(?:dispatch|pane|session):[A-Za-z0-9._:-]{1,128}")
MAX_OWNER_BYTES = 256


@dataclass(frozen=True, slots=True)
class Layout:
    """Child names a root leaves alone, and shared child roots it cleans one level down."""

    skip: tuple[str, ...] = ()
    descend: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Tree:
    """One walk's results: newest mtime anywhere in the tree, file bytes and inodes."""

    newest: float
    size: int
    inodes: int
    writable: bool = True
    sockets: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class FastTmp:
    path: Path | None
    byte_watermark_pct: float | None
    inode_watermark_pct: float | None
    max_age_hours: float
    layout: Layout = field(default_factory=Layout)


@dataclass(frozen=True, slots=True)
class DiskScratch:
    path: Path | None
    max_age_days: float
    max_size_gb: float | None


@dataclass(frozen=True, slots=True)
class Settings:
    fast_tmp: FastTmp
    disk_scratch: DiskScratch


@dataclass(slots=True)
class Report:
    dry_run: bool
    in_use: set[Path] = field(default_factory=set)
    reclaimed_bytes: int = 0
    reclaimed_inodes: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    unreadable_processes: list[str] = field(default_factory=list)


class CleanError(Exception):
    """A configured path or host.toml file could not be used."""


def config_file(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    xdg = os.environ.get("XDG_CONFIG_HOME")
    home = os.environ.get("HOME")
    base = Path(xdg) if xdg else (Path(home) if home else Path.home()) / ".config"
    return base / "agent-practice" / "host.toml"


def parse_host_toml(text: str) -> dict[str, dict[str, str]]:
    tables: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            tables.setdefault(current, {})
            continue
        if "=" not in line:
            raise CleanError(f"invalid host.toml line: {raw}")
        key, _, value = line.partition("=")
        name, val = key.strip(), value.strip()
        if not name or not val or not all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in name):
            raise CleanError(f"invalid host.toml line: {raw}")
        if current is None:
            if name in {"fast_tmp", "disk_scratch"}:
                raise CleanError(f"invalid host.toml line: {raw}")
            continue
        tables[current][name] = val.strip('"').strip("'")
    return tables


def as_float(raw: str | None, name: str) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise CleanError(f"{name} must be a number: {raw}") from exc
    if value < 0:
        raise CleanError(f"{name} must be >= 0: {raw}")
    return value


def as_names(raw: str | None, name: str) -> tuple[str, ...]:
    if raw is None or raw == "":
        return ()
    if not (raw.startswith("[") and raw.endswith("]")):
        raise CleanError(f"{name} must be a list of names: {raw}")
    names = [part.strip().strip('"').strip("'") for part in raw[1:-1].split(",")]
    return tuple(part for part in names if part)


def watermark(table: dict[str, str], key: str) -> float | None:
    """Read an explicit eviction watermark; warn_*_pct keys are spill warnings and never count."""
    value = as_float(table.get(key), f"fast_tmp.{key}")
    if value is not None and value > 100:
        raise CleanError(f"fast_tmp.{key} must be <= 100")
    return value


def resolve_dir(raw: str | None, label: str) -> Path | None:
    if raw is None or raw == "":
        return None
    path = Path(raw).expanduser()
    try:
        accessible = path.is_dir()
    except OSError as exc:
        raise CleanError(f"{label} is not an accessible directory: {raw}") from exc
    if not accessible:
        raise CleanError(f"{label} is not an accessible directory: {raw}")
    return path.resolve()


def env_dir(name: str) -> Path | None:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return None
    return resolve_dir(raw, name)


def load_settings(path: Path) -> Settings:
    tables: dict[str, dict[str, str]] = {}
    try:
        present = path.is_file()
    except OSError as exc:
        raise CleanError(f"cannot read {path}: {exc}") from exc
    if present:
        try:
            tables = parse_host_toml(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            raise CleanError(f"cannot read {path}: {exc}") from exc
    fast = tables.get("fast_tmp", {})
    disk = tables.get("disk_scratch", {})
    fast_path = resolve_dir(fast.get("path"), "fast_tmp.path") if "path" in fast else env_dir("TMPDIR")
    disk_path = (
        resolve_dir(disk.get("path"), "disk_scratch.path")
        if "path" in disk
        else env_dir("BUILD_SCRATCH_ROOT")
    )
    layout = Layout(
        DEFAULT_FAST_SKIP + as_names(fast.get("skip"), "fast_tmp.skip"),
        DEFAULT_FAST_DESCEND + as_names(fast.get("descend"), "fast_tmp.descend"),
    )
    age_hours = as_float(fast.get("max_age_hours"), "fast_tmp.max_age_hours")
    age_days = as_float(disk.get("max_age_days"), "disk_scratch.max_age_days")
    return Settings(
        FastTmp(
            fast_path,
            watermark(fast, "byte_watermark_pct"),
            watermark(fast, "inode_watermark_pct"),
            DEFAULT_FAST_AGE_HOURS if age_hours is None else age_hours,
            layout,
        ),
        DiskScratch(
            disk_path,
            DEFAULT_DISK_AGE_DAYS if age_days is None else age_days,
            as_float(disk.get("max_size_gb"), "disk_scratch.max_size_gb"),
        ),
    )


def _windows_pid_alive(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() == 5
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return True
        return code.value == 259
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def pid_alive(pid: int) -> bool:
    """Signal 0 probes on POSIX; on Windows os.kill would terminate the process, so ask the kernel."""
    if pid <= 0:
        return False
    if os.name == "nt":
        return pid <= MAX_WINDOWS_PID and _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError, ValueError):
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_pid(path: Path) -> int | None:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PID_FILE_BYTES:
            return None
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    pid = int(text) if text.isascii() and text.isdecimal() else 0
    return pid if pid > 0 else None


def lock_files(root: Path) -> list[Path]:
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    return [entry for entry in entries if lock_name(entry.name)]


def socket_live(path: Path) -> bool:
    if not hasattr(socket, "AF_UNIX"):
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.05)
        sock.connect(str(path))
    except TimeoutError:
        return True
    except OSError as exc:
        return exc.errno not in {errno.ECONNREFUSED, errno.ENOENT, errno.ENOTSOCK, errno.ECONNRESET}
    else:
        return True
    finally:
        sock.close()


def try_exclusive_lock(path: Path) -> int | None:
    if os.name != "posix":
        return -1
    try:
        import fcntl
    except ImportError:
        return -1
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return -1
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def release_lock(fd: int | None) -> None:
    if fd is None or fd < 0:
        return
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    except (ImportError, OSError):
        pass
    os.close(fd)


def flock_busy(path: Path) -> bool:
    fd = try_exclusive_lock(path)
    if fd is None:
        return True
    release_lock(fd)
    return False


def owned_by_user(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return True
    return info.st_uid == getuid()


def mapped_paths(process: Path) -> list[Path]:
    text = (process / "maps").read_text(encoding="utf-8", errors="replace")
    found: list[Path] = []
    for line in text.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and fields[5].startswith("/"):
            found.append(Path(fields[5].removesuffix(" (deleted)")))
    return found


def environ_tmpdir(process: Path) -> Path | None:
    raw = (process / "environ").read_bytes()
    for entry in raw.split(b"\0"):
        if entry.startswith(b"TMPDIR="):
            value = os.fsdecode(entry[len(b"TMPDIR=") :])
            return Path(os.path.realpath(value)) if value.startswith("/") else None
    return None


def process_handles(process: Path, *, handles: bool) -> tuple[list[Path], list[Path], bool]:
    """Return the cwd and fd links, mapped and TMPDIR paths, and whether any read was refused."""
    links = [process / "cwd"]
    targets: list[Path] = []
    blocked = False
    if handles:
        try:
            links.extend((process / "fd").iterdir())
            targets.extend(mapped_paths(process))
        except OSError:
            blocked = True
    try:
        tmpdir = environ_tmpdir(process)
    except OSError:
        blocked = True
        tmpdir = None
    if tmpdir is not None:
        targets.append(tmpdir)
    return links, targets, blocked


def process_paths_in_use(skip_own_handles: bool = False, unreadable: list[str] | None = None) -> set[Path]:
    """Take one procfs snapshot of cwd, fd, mapped-file and TMPDIR paths of the user's processes.

    With skip_own_handles, this process's fds and maps are left out so locks it holds do not count.
    A non-dumpable process whose fds, maps or environ cannot be read contributes only what was
    readable, and its PID is appended to unreadable so the caller can report the skip.
    """
    paths: set[Path] = set()
    if sys.platform != "linux":
        return paths
    own = str(os.getpid())
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal() or not owned_by_user(process):
            continue
        handles = not (skip_own_handles and process.name == own)
        links, targets, blocked = process_handles(process, handles=handles)
        if blocked and unreadable is not None and process.exists():
            unreadable.append(process.name)
        for link in links:
            with suppress(OSError):
                targets.append(link.readlink())
        for target in targets:
            if target.is_absolute():
                paths.add(target)
                paths.update(target.parents)
    return paths


def pid_name(name: str) -> bool:
    return name in PID_NAMES or name.endswith(".pid")


def lock_name(name: str) -> bool:
    return pid_name(name) or name.endswith(".lock")


def lock_reason(path: Path, *, check_lock: bool) -> str | None:
    if check_lock and flock_busy(path):
        return "active-lock"
    if pid_name(path.name):
        pid = read_pid(path)
        if pid is not None and pid_alive(pid):
            return "active-pid"
    return None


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


def scan(path: Path) -> Tree:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        return Tree(info.st_mtime, 0, 0)
    if not stat.S_ISDIR(info.st_mode):
        return Tree(info.st_mtime, info.st_size, 1)
    newest, size, inodes = info.st_mtime, 0, 1
    writable = True
    sockets: list[Path] = []
    pending = [str(path)]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except FileNotFoundError:
            continue
        writable = writable and os.access(current, os.W_OK | os.X_OK)
        for entry in entries:
            try:
                entry_info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            inodes += 1
            newest = max(newest, entry_info.st_mtime)
            if stat.S_ISDIR(entry_info.st_mode) and not entry.is_junction():
                pending.append(entry.path)
            elif stat.S_ISSOCK(entry_info.st_mode):
                sockets.append(Path(entry.path))
            elif not stat.S_ISLNK(entry_info.st_mode):
                size += entry_info.st_size
    return Tree(newest, size, inodes, writable, tuple(sockets))


def tree_socket_live(tree: Tree) -> bool:
    """A live socket at any depth of a scanned tree; the child-level check sees only the top."""
    return any(socket_live(path) for path in tree.sockets)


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


def eligible_child(path: Path, report: Report, tree: Tree | None = None) -> int | None:
    try:
        missing = path.is_symlink() or not path.exists()
    except OSError:
        report.skipped.append({"path": str(path), "reason": "unreadable"})
        return None
    if missing:
        return None
    if not owned_by_user(path):
        report.skipped.append({"path": str(path), "reason": "not-owned"})
        return None
    if path in report.in_use:
        report.skipped.append({"path": str(path), "reason": "skipped-in-use"})
        return None
    held: int | None = -1
    if path.is_dir():
        held = try_exclusive_lock(path)
        if held is None:
            report.skipped.append({"path": str(path), "reason": "active-lock"})
            return None
    reason = active_reason(path)
    if reason is None and tree is not None and tree_socket_live(tree):
        reason = "active-socket"
    if reason is not None:
        release_lock(held)
        report.skipped.append({"path": str(path), "reason": reason})
        return None
    return held


def list_children(root: Path) -> list[Path]:
    try:
        return list(root.iterdir())
    except OSError as exc:
        raise CleanError(f"cannot list {root}: {exc}") from exc


def matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def shared_root(path: Path, layout: Layout) -> bool:
    if not matches(path.name, layout.descend):
        return False
    try:
        return path.is_dir() and not path.is_symlink() and owned_by_user(path)
    except OSError:
        return False


def candidates(root: Path, layout: Layout, report: Report) -> list[tuple[Path, Tree]]:
    paths: list[Path] = []
    for child in list_children(root):
        if matches(child.name, layout.skip):
            report.skipped.append({"path": str(child), "reason": "excluded"})
        elif shared_root(child, layout):
            try:
                paths.extend(child.iterdir())
            except OSError:
                report.skipped.append({"path": str(child), "reason": "unreadable"})
        else:
            paths.append(child)
    found: list[tuple[Path, Tree]] = []
    for path in paths:
        try:
            if path.is_symlink():
                continue
            found.append((path, scan(path)))
        except FileNotFoundError:
            continue
        except OSError:
            report.skipped.append({"path": str(path), "reason": "unreadable"})
    found.sort(key=lambda item: item[1].newest)
    return found


Held = list[tuple[Path, Tree, int]]


def remove_held(path: Path, tree: Tree, held: int, report: Report) -> int:
    try:
        return remove_path(path, tree, report)
    finally:
        release_lock(held)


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
    if flock_busy(root):
        report.skipped.append({"path": str(root), "reason": "active-lock"})
        return
    found = candidates(root, layout or Layout(), report)
    held_bytes = sum(tree.size for _path, tree in found)
    remaining: Held = []
    try:
        held_bytes -= age_pass(found, max_age, still_over is not None, report, remaining)
        while remaining and still_over is not None and still_over(held_bytes):
            child, tree, held = remaining.pop(0)
            held_bytes -= remove_held(child, tree, held, report)
    finally:
        for _child, _tree, held in remaining:
            release_lock(held)


def clean_disk(settings: DiskScratch, report: Report) -> None:
    root = settings.path
    if root is None:
        return
    limit = settings.max_size_gb

    def still_over(held_bytes: int) -> bool:
        return limit is not None and held_bytes > limit * (1024**3)

    clean_root(root, settings.max_age_days * 86400, still_over if limit is not None else None, report)


def clean_fast(settings: FastTmp, report: Report) -> None:
    root = settings.path
    if root is None:
        return

    def still_over(_held_bytes: int) -> bool:
        return fs_pressure(
            root,
            settings.byte_watermark_pct,
            settings.inode_watermark_pct,
            report.reclaimed_bytes if report.dry_run else 0,
            report.reclaimed_inodes if report.dry_run else 0,
        )

    pressure = settings.byte_watermark_pct is not None or settings.inode_watermark_pct is not None
    clean_root(root, settings.max_age_hours * 3600, still_over if pressure else None, report, settings.layout)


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
    roots: list[Path] = []
    for root in (settings.fast_tmp.path, settings.disk_scratch.path):
        if root is not None and root not in roots:
            roots.append(root)
    return roots


def clean_owner(settings: Settings, owner: str, report: Report) -> None:
    """Remove this owner's marked runs at any age once each is locked and no process uses it.

    Locks are taken before the procfs snapshot, so a build cannot open the run in between.
    """
    held: Held = []
    try:
        for root in owner_roots(settings):
            if flock_busy(root):
                continue
            for child in list_children(root):
                if not owner_marker_matches(child, owner):
                    continue
                fd = eligible_child(child, report)
                if fd is not None:
                    held.append((child, Tree(0.0, 0, 0), fd))
        report.in_use = process_paths_in_use(skip_own_handles=True, unreadable=report.unreadable_processes)
        while held:
            child, _tree, fd = held.pop(0)
            if child in report.in_use:
                release_lock(fd)
                report.skipped.append({"path": str(child), "reason": "skipped-in-use"})
                continue
            try:
                tree = scan(child)
            except OSError:
                release_lock(fd)
                report.skipped.append({"path": str(child), "reason": "unreadable"})
                continue
            if tree_socket_live(tree):
                release_lock(fd)
                report.skipped.append({"path": str(child), "reason": "active-socket"})
                continue
            try:
                remove_held(child, tree, fd, report)
            except CleanError:
                report.skipped.append({"path": str(child), "reason": "remove-failed"})
    finally:
        for _child, _tree, fd in held:
            release_lock(fd)


HELP = """Usage: clean-scratch [OPTIONS]

Reclaim stale scratch and temp directories. Default is --dry-run.

Options:
  --dry-run         report reclaimable paths without deleting
  --apply           delete eligible stale paths
  --json            write a JSON report to stdout
  --config PATH     host.toml path; default is XDG agent-practice/host.toml
  --owner KIND:ID   only this owner's marked build runs, at any age
  -h, --help        show this help text and exit
"""


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="clean-scratch",
        description="Reclaim stale scratch and temp directories. Default is --dry-run.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="report reclaimable paths without deleting")
    parser.add_argument("--apply", action="store_true", help="delete eligible stale paths")
    parser.add_argument("--json", action="store_true", help="write a JSON report to stdout")
    parser.add_argument("--config", type=Path, help="host.toml path; default is XDG agent-practice/host.toml")
    parser.add_argument("--owner", help="only this owner's marked build runs, at any age")
    args = parser.parse_args(argv)
    if args.dry_run and args.apply:
        parser.error("use either --dry-run or --apply")
    owner: str | None = args.owner
    if owner is not None and OWNER_RE.fullmatch(owner) is None:
        parser.error("--owner must be dispatch:, pane: or session: plus [A-Za-z0-9._:-]{1,128}")
    return args


def emit(report: Report, as_json: bool) -> None:
    if as_json:
        payload: Mapping[str, object] = {
            "dry_run": report.dry_run,
            "reclaimed_bytes": report.reclaimed_bytes,
            "reclaimed_inodes": report.reclaimed_inodes,
            "removed": report.removed,
            "skipped": report.skipped,
            "unreadable_processes": report.unreadable_processes,
        }
        print(json.dumps(payload, indent=2))
        return
    prefix = "dry-run: would reclaim" if report.dry_run else "reclaimed"
    print(f"{prefix} {report.reclaimed_bytes} bytes and {report.reclaimed_inodes} inodes")
    for item in report.skipped:
        print(f"skipped {item['path']}: {item['reason']}")
    if report.unreadable_processes:
        pids = " ".join(report.unreadable_processes)
        print(f"note: ignored unreadable fds, maps or environ of same-user processes: {pids}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.help:
        print(HELP, end="")
        return 0
    try:
        settings = load_settings(config_file(args.config))
        owner: str | None = args.owner
        if owner is not None:
            report = Report(dry_run=not args.apply)
            clean_owner(settings, owner, report)
        else:
            report = Report(dry_run=not args.apply)
            report.in_use = process_paths_in_use(unreadable=report.unreadable_processes)
            clean_fast(settings.fast_tmp, report)
            clean_disk(settings.disk_scratch, report)
    except (CleanError, OSError) as exc:
        print(f"clean-scratch: {exc}", file=sys.stderr)
        return 1
    emit(report, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
