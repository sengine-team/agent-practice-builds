"""Answer whether a scratch path is in use by a live process via /proc; never deletes anything."""

from __future__ import annotations

import os
import sys
from contextlib import suppress
from pathlib import Path

from ..host import PROC


def owned_by_user(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return True
    return info.st_uid == getuid()


def path_in_use(path: Path, paths: set[Path]) -> bool:
    """Linux maps prints newlines as literal backslash-012, even in mixed names."""
    return path in paths or ("\n" in str(path) and Path(str(path).replace("\n", r"\012")) in paths)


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
            if value.startswith("/"):
                return Path(os.path.realpath(value))
            return None
    return None


def cmdline_paths(process: Path) -> list[Path]:
    raw = (process / "cmdline").read_bytes()
    found: list[Path] = []
    for token in raw.split(b"\0"):
        if not token:
            continue
        text = os.fsdecode(token)
        candidate = text.partition("=")[2] if not text.startswith("/") and "=" in text else text
        if not candidate.startswith("/"):
            continue
        path = Path(candidate)
        found.append(path)
        resolved = Path(os.path.realpath(path))
        if resolved != path:
            found.append(resolved)
    return found


def process_handles(
    process: Path,
    *,
    handles: bool,
    include_cmdline: bool = True,
) -> tuple[list[Path], list[Path], bool]:
    """Return cwd, root and fd links, mapped, cmdline and TMPDIR paths, and whether any read was refused."""
    links = [process / "cwd", process / "root"]
    targets: list[Path] = []
    blocked = False
    if handles:
        try:
            links.extend((process / "fd").iterdir())
            targets.extend(mapped_paths(process))
        except OSError:
            blocked = True
    if include_cmdline:
        try:
            targets.extend(cmdline_paths(process))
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


def link_targets(links: list[Path]) -> list[Path]:
    targets: list[Path] = []
    for link in links:
        with suppress(OSError):
            targets.append(link.readlink())
    return targets


def process_paths_in_use(skip_own_handles: bool = False, unreadable: list[str] | None = None) -> set[Path]:
    """Take one procfs snapshot of cwd, root, fd, mapped-file, cmdline and TMPDIR paths of the user's processes.

    With skip_own_handles, this process's fds and maps are left out so locks it holds do not count.
    A non-dumpable process whose fds, maps or environ cannot be read contributes only what was
    readable, and its PID is appended to unreadable so the caller can report the skip.
    """
    paths: set[Path] = set()
    if sys.platform != "linux":
        return paths
    own = str(os.getpid())
    for process in PROC.iterdir():
        if not process.name.isdecimal() or not owned_by_user(process):
            continue
        handles = not (skip_own_handles and process.name == own)
        links, targets, blocked = process_handles(process, handles=handles, include_cmdline=process.name != own)
        targets.extend(link_targets(links))
        if blocked and unreadable is not None and process.exists():
            unreadable.append(process.name)
        for target in targets:
            if target.is_absolute():
                paths.add(target)
                paths.update(target.parents)
    return paths
