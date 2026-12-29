"""Tree scanning, mtime/ctime age tracking, and mount-boundary guards for clean-scratch."""

from __future__ import annotations

import os
import stat
from contextlib import suppress
from dataclasses import dataclass, field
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


def is_mount_boundary(path: Path, info: os.stat_result, expected_dev: int, mounts: frozenset[Path], is_dir: bool) -> bool:
    return info.st_dev != expected_dev or path in mounts or (is_dir and os.path.ismount(path))


def is_directory(entry: os.DirEntry[str], info: os.stat_result) -> bool:
    return stat.S_ISDIR(info.st_mode) and not entry.is_junction()


@dataclass(slots=True)
class Walk:
    """Running totals of one tree walk, and the directories still to read."""

    device: int
    mounts: frozenset[Path]
    newest: float
    pending: list[str]
    size: int = 0
    inodes: int = 1
    writable: bool = True
    cross_device: bool = False
    sockets: list[Path] = field(default_factory=list)

    def visit(self, entry: os.DirEntry[str]) -> None:
        """Count one entry, or note that it is on another filesystem and stay out of it."""
        path = Path(entry.path)
        if path in self.mounts:
            self.cross_device = True
            return
        info = entry.stat(follow_symlinks=False)
        is_dir = is_directory(entry, info)
        if is_mount_boundary(path, info, self.device, self.mounts, is_dir):
            self.cross_device = True
            return
        self.inodes += 1
        self.newest = max(self.newest, info.st_mtime, info.st_ctime)
        if is_dir:
            self.pending.append(entry.path)
        elif stat.S_ISSOCK(info.st_mode):
            self.sockets.append(path)
        elif not stat.S_ISLNK(info.st_mode):
            self.size += info.st_size

    def read_directory(self, folder: str) -> None:
        """Visit a directory's entries; anything deleted meanwhile is skipped."""
        with suppress(FileNotFoundError):
            entries = list(os.scandir(folder))
            self.writable = self.writable and os.access(folder, os.W_OK | os.X_OK)
            for entry in entries:
                with suppress(FileNotFoundError):
                    self.visit(entry)

    def result(self) -> Tree:
        return Tree(self.newest, self.size, self.inodes, self.writable, tuple(self.sockets), self.cross_device)


def scan(path: Path, mounts: frozenset[Path] = frozenset(), recent_after: float = float("inf")) -> Tree:
    """Walk one tree until it is done or newer than recent_after; past that, only newest may be used."""
    info = path.lstat()
    newest = max(info.st_mtime, info.st_ctime)
    if stat.S_ISLNK(info.st_mode):
        return Tree(newest, 0, 0)
    is_root_dir = stat.S_ISDIR(info.st_mode)
    if is_mount_boundary(path, info, path.parent.lstat().st_dev, mounts, is_root_dir):
        return Tree(newest, 0, 1, writable=False, cross_device=True)
    if not is_root_dir:
        return Tree(newest, info.st_size, 1)
    walk = Walk(info.st_dev, mounts, newest, [str(path)])
    while walk.pending and walk.newest <= recent_after:
        walk.read_directory(walk.pending.pop())
    return walk.result()
