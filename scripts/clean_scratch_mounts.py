"""Tree scanning, mtime/ctime age tracking, and mount-boundary guards for clean-scratch."""

from __future__ import annotations

import os
import re
import stat
import sys
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Tree:
    """One walk's results: newest timestamp anywhere in the tree, file bytes, inodes and safety flags."""

    newest: float
    size: int
    inodes: int
    writable: bool = True
    sockets: tuple[Path, ...] = ()
    cross_device: bool = False
    newest_ctime: float = 0.0
    repositories: tuple[Path, ...] = ()
    identity: tuple[int, int] | None = None


def mount_entry(fields: list[str], seen: set[str]) -> Path:
    if (len(fields) < 10 or not all(fields) or fields[-4] != "-"
            or not fields[0].isdecimal() or fields[0] in seen or not fields[1].isdecimal()
            or not re.fullmatch(r"[0-9]+:[0-9]+", fields[2])
            or not fields[4].startswith("/") or "\0" in fields[4] or re.search(r"\\(?!040|011|012|134)", fields[4])):
        raise OSError("invalid mount table")
    seen.add(fields[0])
    return Path(fields[4].replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\"))


def mount_points() -> frozenset[Path]:
    if sys.platform != "linux":
        raise OSError("mount inspection unavailable")
    text = os.fsdecode(Path("/proc/self/mountinfo").read_bytes())
    if not text.endswith("\n"):
        raise OSError("truncated mount table")
    seen: set[str] = set()
    mounts = frozenset(mount_entry(line.split(" "), seen) for line in text[:-1].split("\n"))
    if Path("/") not in mounts:
        raise OSError("incomplete mount table")
    return mounts


def is_mount_boundary(path: Path, info: os.stat_result, expected_dev: int, mounts: frozenset[Path], is_dir: bool) -> bool:
    return info.st_dev != expected_dev or path in mounts or (is_dir and os.path.ismount(path))


def git_metadata(directory: Path, names: set[str]) -> list[Path]:
    found = [directory / ".git"] if ".git" in names else []
    if directory.name != ".git" and "HEAD" in names and names & {"objects", "refs", "config", "commondir"}:
        found.append(directory)
    return found


def is_directory(entry: os.DirEntry[str], info: os.stat_result) -> bool:
    return stat.S_ISDIR(info.st_mode) and not entry.is_junction()


def scan(path: Path, mounts: frozenset[Path] = frozenset(), *, strict: bool = False) -> Tree:
    info = path.lstat()
    newest_ctime = info.st_ctime
    newest = max(info.st_mtime, newest_ctime)
    if stat.S_ISLNK(info.st_mode):
        return Tree(newest, 0, 0)
    is_root_dir = stat.S_ISDIR(info.st_mode)
    if is_mount_boundary(path, info, path.parent.lstat().st_dev, mounts, is_root_dir):
        return Tree(newest, 0, 1, writable=False, cross_device=True)
    if not is_root_dir:
        return Tree(newest, info.st_size, 1)
    root_dev, size, inodes, writable, cross_device = info.st_dev, 0, 1, True, False
    sockets: list[Path] = []
    repositories: list[Path] = []
    pending = [str(path)]
    missing = nullcontext() if strict else suppress(FileNotFoundError)
    while pending:
        current = pending.pop()
        with missing:
            entries = list(os.scandir(current))
            if strict:
                repositories.extend(git_metadata(Path(current), {entry.name for entry in entries}))
            writable = writable and os.access(current, os.W_OK | os.X_OK)
            for entry in entries:
                with missing:
                    entry_path = Path(entry.path)
                    if entry_path in mounts:
                        cross_device = True
                        continue
                    entry_info = entry.stat(follow_symlinks=False)
                    is_dir = is_directory(entry, entry_info)
                    if is_mount_boundary(entry_path, entry_info, root_dev, mounts, is_dir):
                        cross_device = True
                        continue
                    inodes += 1
                    newest_ctime = max(newest_ctime, entry_info.st_ctime)
                    newest = max(newest, entry_info.st_mtime, entry_info.st_ctime)
                    if is_dir:
                        pending.append(entry.path)
                    elif stat.S_ISSOCK(entry_info.st_mode):
                        sockets.append(entry_path)
                    elif not stat.S_ISLNK(entry_info.st_mode):
                        size += entry_info.st_size
    return Tree(newest, size, inodes, writable, tuple(sockets), cross_device, newest_ctime, tuple(sorted(repositories)), (info.st_dev, info.st_ino))
