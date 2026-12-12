#!/usr/bin/env python3
"""Reclaim stale scratch and temp directories from optional host.toml settings."""

from __future__ import annotations

import argparse
import errno
import json
import os
import shutil
import socket
import stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

LOCK_NAMES = frozenset({"lock", ".lock", "pid", ".pid"})
DEFAULT_FAST_AGE_HOURS = 24.0
DEFAULT_DISK_AGE_DAYS = 7.0


@dataclass(frozen=True, slots=True)
class FastTmp:
    path: Path | None
    byte_watermark_pct: float | None
    inode_watermark_pct: float | None
    max_age_hours: float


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
    reclaimed_bytes: int = 0
    reclaimed_inodes: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)


class CleanError(Exception):
    """A configured path or host.toml file could not be used."""


def config_file(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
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
        if current is None or "=" not in line:
            raise CleanError(f"invalid host.toml line: {raw}")
        key, _, value = line.partition("=")
        tables[current][key.strip()] = value.strip().strip('"').strip("'")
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
    byte_pct = as_float(fast.get("byte_watermark_pct"), "fast_tmp.byte_watermark_pct")
    inode_pct = as_float(fast.get("inode_watermark_pct"), "fast_tmp.inode_watermark_pct")
    for pct, name in ((byte_pct, "byte_watermark_pct"), (inode_pct, "inode_watermark_pct")):
        if pct is not None and pct > 100:
            raise CleanError(f"fast_tmp.{name} must be <= 100")
    age_hours = as_float(fast.get("max_age_hours"), "fast_tmp.max_age_hours")
    age_days = as_float(disk.get("max_age_days"), "disk_scratch.max_age_days")
    return Settings(
        FastTmp(
            fast_path,
            byte_pct,
            inode_pct,
            DEFAULT_FAST_AGE_HOURS if age_hours is None else age_hours,
        ),
        DiskScratch(
            disk_path,
            DEFAULT_DISK_AGE_DAYS if age_days is None else age_days,
            as_float(disk.get("max_size_gb"), "disk_scratch.max_size_gb"),
        ),
    )


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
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
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    digits = ""
    for char in text:
        if char.isdigit():
            digits += char
        elif digits:
            break
    if not digits:
        return None
    return int(digits)


def lock_files(root: Path) -> list[Path]:
    found: list[Path] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return found
    for entry in entries:
        name = entry.name
        if name in LOCK_NAMES or name.endswith((".lock", ".pid")):
            found.append(entry)
    return found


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


def lock_name(name: str) -> bool:
    return name in LOCK_NAMES or name.endswith((".lock", ".pid"))


def lock_reason(path: Path, *, check_lock: bool) -> str | None:
    if check_lock and flock_busy(path):
        return "active-lock"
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


def dir_active_reason(path: Path, *, check_self_lock: bool) -> str | None:
    if check_self_lock and flock_busy(path):
        return "active-lock"
    for lock in lock_files(path):
        reason = lock_reason(lock, check_lock=True)
        if reason is not None:
            return reason
    return dir_socket_reason(path)


def active_reason(path: Path, *, check_self_lock: bool = True) -> str | None:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return "unreadable"
    if stat.S_ISSOCK(mode):
        return "active-socket" if socket_live(path) else None
    if stat.S_ISDIR(mode):
        return dir_active_reason(path, check_self_lock=check_self_lock)
    if lock_name(path.name):
        return lock_reason(path, check_lock=check_self_lock)
    return None


def raise_walk_error(error: OSError) -> None:
    raise error


def measure(path: Path) -> tuple[int, int]:
    bytes_total = 0
    inodes = 0
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        return 0, 0
    if not stat.S_ISDIR(info.st_mode):
        return info.st_size, 1
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False, onerror=raise_walk_error):
        current = Path(dirpath)
        inodes += 1
        kept: list[str] = []
        for name in dirnames:
            child = current / name
            if child.is_symlink():
                inodes += 1
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            child = current / name
            try:
                info = child.lstat()
            except FileNotFoundError:
                continue
            inodes += 1
            if not stat.S_ISLNK(info.st_mode):
                bytes_total += info.st_size
    return bytes_total, inodes


def mtime_or_zero(path: Path) -> float:
    try:
        return path.lstat().st_mtime
    except FileNotFoundError:
        return 0.0


def newest_mtime(path: Path) -> float:
    newest = path.lstat().st_mtime
    if not path.is_dir() or path.is_symlink():
        return newest
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False, onerror=raise_walk_error):
        current = Path(dirpath)
        for name in [*dirnames, *filenames]:
            newest = max(newest, mtime_or_zero(current / name))
    return newest


def sort_mtime(path: Path) -> float:
    try:
        return newest_mtime(path)
    except OSError:
        return time.time()


def age_seconds(path: Path) -> float:
    try:
        return max(0.0, time.time() - newest_mtime(path))
    except OSError:
        return 0.0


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


def tree_bytes(path: Path) -> int:
    return measure(path)[0]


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


def remove_path(path: Path, report: Report) -> None:
    size, inodes = measure(path)
    report.reclaimed_bytes += size
    report.reclaimed_inodes += inodes
    report.removed.append(str(path))
    if report.dry_run:
        return
    try:
        if path.is_dir() and not path.is_symlink() and not is_reparse_dir(path):
            shutil.rmtree(path)
        elif is_reparse_dir(path):
            path.rmdir()
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        raise CleanError(f"cannot remove {path}: {exc}") from exc


def eligible_child(path: Path, report: Report) -> int | None:
    try:
        missing = path.is_symlink() or not path.exists()
    except OSError:
        report.skipped.append({"path": str(path), "reason": "unreadable"})
        return None
    if missing:
        return None
    try:
        newest_mtime(path)
        measure(path)
    except OSError:
        report.skipped.append({"path": str(path), "reason": "unreadable"})
        return None
    if not owned_by_user(path):
        report.skipped.append({"path": str(path), "reason": "not-owned"})
        return None
    held: int | None = -1
    if path.is_dir():
        held = try_exclusive_lock(path)
        if held is None:
            report.skipped.append({"path": str(path), "reason": "active-lock"})
            return None
    reason = active_reason(path, check_self_lock=False)
    if reason is not None:
        release_lock(held)
        report.skipped.append({"path": str(path), "reason": reason})
        return None
    return held


def clean_root(root: Path, max_age: float, still_over: Callable[[], bool] | None, report: Report) -> None:
    reason = active_reason(root)
    if reason == "unreadable":
        raise CleanError(f"cannot list {root}")
    if reason is not None:
        report.skipped.append({"path": str(root), "reason": reason})
        return
    try:
        children = sorted(root.iterdir(), key=sort_mtime)
    except OSError as exc:
        raise CleanError(f"cannot list {root}: {exc}") from exc
    remaining: list[tuple[Path, int]] = []
    try:
        for child in children:
            held = eligible_child(child, report)
            if held is None:
                continue
            if age_seconds(child) >= max_age:
                try:
                    remove_path(child, report)
                finally:
                    release_lock(held)
                continue
            remaining.append((child, held))
        while remaining and still_over is not None and still_over():
            child, held = remaining.pop(0)
            try:
                remove_path(child, report)
            finally:
                release_lock(held)
    finally:
        for _child, held in remaining:
            release_lock(held)


def clean_disk(settings: DiskScratch, report: Report) -> None:
    root = settings.path
    if root is None:
        return

    def still_over() -> bool:
        if settings.max_size_gb is None:
            return False
        used = 0
        try:
            children = list(root.iterdir())
        except OSError as exc:
            raise CleanError(f"cannot list {root}: {exc}") from exc
        for child in children:
            try:
                if child.is_symlink() or str(child) in report.removed:
                    continue
                used += tree_bytes(child)
            except OSError as exc:
                raise CleanError(f"cannot measure {child}: {exc}") from exc
        return used > settings.max_size_gb * (1024**3)

    clean_root(root, settings.max_age_days * 86400, still_over if settings.max_size_gb is not None else None, report)


def clean_fast(settings: FastTmp, report: Report) -> None:
    root = settings.path
    if root is None:
        return

    def still_over() -> bool:
        return fs_pressure(
            root,
            settings.byte_watermark_pct,
            settings.inode_watermark_pct,
            report.reclaimed_bytes if report.dry_run else 0,
            report.reclaimed_inodes if report.dry_run else 0,
        )

    pressure = settings.byte_watermark_pct is not None or settings.inode_watermark_pct is not None
    clean_root(root, settings.max_age_hours * 3600, still_over if pressure else None, report)


HELP = """Usage: clean-scratch [OPTIONS]

Reclaim stale scratch and temp directories. Default is --dry-run.

Options:
  --dry-run         report reclaimable paths without deleting
  --apply           delete eligible stale paths
  --json            write a JSON report to stdout
  --config PATH     host.toml path; default is XDG agent-practice/host.toml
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
    args = parser.parse_args(argv)
    if args.dry_run and args.apply:
        parser.error("use either --dry-run or --apply")
    return args


def emit(report: Report, as_json: bool) -> None:
    if as_json:
        payload: Mapping[str, object] = {
            "dry_run": report.dry_run,
            "reclaimed_bytes": report.reclaimed_bytes,
            "reclaimed_inodes": report.reclaimed_inodes,
            "removed": report.removed,
            "skipped": report.skipped,
        }
        print(json.dumps(payload, indent=2))
        return
    prefix = "dry-run: would reclaim" if report.dry_run else "reclaimed"
    print(f"{prefix} {report.reclaimed_bytes} bytes and {report.reclaimed_inodes} inodes")
    for item in report.skipped:
        print(f"skipped {item['path']}: {item['reason']}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.help:
        print(HELP, end="")
        return 0
    report = Report(dry_run=not args.apply)
    try:
        settings = load_settings(config_file(args.config))
        clean_fast(settings.fast_tmp, report)
        clean_disk(settings.disk_scratch, report)
    except (CleanError, OSError) as exc:
        print(f"clean-scratch: {exc}", file=sys.stderr)
        return 1
    emit(report, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
