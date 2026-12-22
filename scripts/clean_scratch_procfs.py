"""Answer whether a scratch path is in use by a live process via /proc; never deletes anything."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

if __package__:
    from . import clean_scratch_locks as _locks
else:
    import clean_scratch_locks as _locks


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


def environ_tmpdir(process: Path, cwd: Path | None = None) -> Path | None:
    raw = (process / "environ").read_bytes()
    for entry in raw.split(b"\0"):
        if entry.startswith(b"TMPDIR="):
            value = os.fsdecode(entry[len(b"TMPDIR=") :])
            if value.startswith("/"):
                return Path(os.path.realpath(value))
            if value and cwd is not None:
                return Path(os.path.realpath(cwd / value))
            return None
    return None


def cmdline_paths(process: Path, cwd: Path | None = None) -> list[Path]:
    raw = (process / "cmdline").read_bytes()
    found: list[Path] = []
    for token in raw.split(b"\0"):
        if not token:
            continue
        text = os.fsdecode(token)
        candidate = text.partition("=")[2] if not text.startswith("/") and "=" in text else text
        if candidate.startswith("/"):
            path = Path(candidate)
        elif cwd is not None and candidate and not candidate.startswith("-"):
            path = cwd / candidate
        else:
            continue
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
    strict: bool = False,
) -> tuple[list[Path], list[Path], bool]:
    """Return cwd, root and fd links, mapped, cmdline and TMPDIR paths, and whether any read was refused."""
    links = [process / "cwd", process / "root"]
    targets: list[Path] = []
    cwd, blocked = read_process_link(process / "cwd") if strict else (None, False)
    if handles:
        try:
            links.extend((process / "fd").iterdir())
            targets.extend(mapped_paths(process))
        except OSError:
            blocked = True
    if include_cmdline:
        try:
            targets.extend(cmdline_paths(process, cwd))
        except OSError:
            blocked = True
    try:
        tmpdir = environ_tmpdir(process, cwd)
    except OSError:
        blocked = True
        tmpdir = None
    if tmpdir is not None:
        targets.append(tmpdir)
    return links, targets, blocked


def read_process_link(link: Path) -> tuple[Path | None, bool]:
    try:
        return link.readlink(), False
    except FileNotFoundError:
        return None, False
    except OSError:
        return None, True


def link_targets(links: list[Path]) -> tuple[list[Path], bool]:
    targets: list[Path] = []
    blocked = False
    for link in links:
        target, refused = read_process_link(link)
        blocked = blocked or refused
        if target is not None:
            targets.append(target)
    return targets, blocked


def process_paths_in_use(skip_own_handles: bool = False, unreadable: list[str] | None = None, *, strict: bool = False) -> set[Path]:
    """Take one procfs snapshot of cwd, root, fd, mapped-file, cmdline and TMPDIR paths of the user's processes.

    With skip_own_handles, this process's fds and maps are left out so locks it holds do not count.
    A non-dumpable process whose fds, maps or environ cannot be read contributes only what was
    readable, and its PID is appended to unreadable so the caller can report the skip.
    """
    paths: set[Path] = set()
    if sys.platform != "linux":
        if strict:
            raise OSError("process inspection unavailable")
        return paths
    own = str(os.getpid())
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal() or (not strict and not owned_by_user(process)):
            continue
        handles = not (skip_own_handles and process.name == own)
        links, targets, blocked = process_handles(process, handles=handles, include_cmdline=process.name != own, strict=strict)
        linked, refused = link_targets(links)
        targets.extend(linked)
        blocked = blocked or (strict and refused)
        if blocked and unreadable is not None and process.exists():
            unreadable.append(process.name)
        for target in targets:
            if target.is_absolute():
                paths.add(target)
                paths.update(target.parents)
    return paths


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
        if stat.S_ISSOCK(child_mode) and _locks.socket_live(child):
            return "active-socket"
    return None


def dir_active_reason(path: Path) -> str | None:
    for lock in _locks.lock_files(path):
        reason = _locks.lock_reason(lock, check_lock=True)
        if reason is not None:
            return reason
    return dir_socket_reason(path)


def active_reason(path: Path) -> str | None:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return "unreadable"
    if stat.S_ISSOCK(mode):
        return "active-socket" if _locks.socket_live(path) else None
    if stat.S_ISDIR(mode):
        return dir_active_reason(path)
    if _locks.lock_name(path.name):
        return _locks.lock_reason(path, check_lock=True)
    return None
