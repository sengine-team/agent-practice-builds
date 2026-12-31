"""Answer whether a scratch path is in use by a live process via /proc; never deletes anything."""

from __future__ import annotations

import os
import sys
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from ..host import PROC

if TYPE_CHECKING:
    from collections.abc import Sequence


def owned_by_user(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    getuid = getattr(os, "getuid", None)
    return True if getuid is None else info.st_uid == getuid()


def path_in_use(path: Path, paths: set[Path]) -> bool:
    """Linux maps prints newlines as literal backslash-012, even in mixed names."""
    return path in paths or ("\n" in str(path) and Path(str(path).replace("\n", r"\012")) in paths)


def _root_prefixes(roots: Sequence[Path] | None) -> tuple[str, ...] | None:
    if roots is None:
        return None
    out: list[str] = []
    for root in roots:
        for item in (str(root), os.path.realpath(str(root))):
            norm = item.rstrip("/") or "/"
            out.extend((norm, norm.replace("\n", r"\012")) if "\n" in norm else (norm,))
    return tuple(dict.fromkeys(out))


def _matches_prefix(raw: str, prefixes: tuple[str, ...] | None) -> bool:
    if prefixes is None:
        return True
    return any(raw.startswith("/") if p == "/" else (raw == p or (raw.startswith(p) and len(raw) > len(p) and raw[len(p)] == "/")) for p in prefixes)


def _mapped_raw(proc_path: str, prefixes: tuple[str, ...] | None) -> list[str]:
    with open(f"{proc_path}/maps", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if prefixes is not None and not any(p in text for p in prefixes):
        return []
    return [raw for line in text.splitlines() if "/" in line and len(f := line.split(maxsplit=5)) == 6 and f[5].startswith("/") and _matches_prefix(raw := f[5].removesuffix(" (deleted)"), prefixes)]


def mapped_paths(process: Path) -> list[Path]:
    return [Path(item) for item in _mapped_raw(str(process), None)]


def _environ_tmpdir(proc_path: str) -> str | None:
    with open(f"{proc_path}/environ", "rb") as fh:
        raw = fh.read()
    if b"TMPDIR=" not in raw:
        return None
    for entry in raw.split(b"\0"):
        if entry.startswith(b"TMPDIR="):
            value = os.fsdecode(entry[7:])
            return value if value.startswith("/") else None
    return None


def _cmdline_raw(proc_path: str) -> list[str]:
    with open(f"{proc_path}/cmdline", "rb") as fh:
        raw = fh.read()
    if b"/" not in raw:
        return []
    out: list[str] = []
    for token in raw.split(b"\0"):
        if b"/" in token:
            t = os.fsdecode(token)
            cand = t.partition("=")[2] if not t.startswith("/") and "=" in t else t
            if cand.startswith("/"):
                out.append(cand)
    return out


def process_handles(process: Path, *, handles: bool, include_cmdline: bool = True) -> tuple[list[Path], list[Path], bool]:
    """Return cwd, root and fd links, mapped, cmdline and TMPDIR paths, and whether any read was refused."""
    links, blocked, proc_path = [process / "cwd", process / "root"], False, str(process)
    targets: list[Path] = []
    if handles:
        try:
            with os.scandir(f"{proc_path}/fd") as it:
                links.extend(Path(entry.path) for entry in it)
            targets.extend(mapped_paths(process))
        except OSError:
            blocked = True
    if include_cmdline:
        try:
            targets.extend(p for cand in _cmdline_raw(proc_path) for p in (Path(cand), Path(os.path.realpath(cand))))
        except OSError:
            blocked = True
    try:
        if (tmpdir := _environ_tmpdir(proc_path)) is not None:
            targets.append(Path(os.path.realpath(tmpdir)))
    except OSError:
        blocked = True
    return links, targets, blocked


def link_targets(links: list[Path]) -> list[Path]:
    out: list[Path] = []
    for link in links:
        with suppress(OSError):
            out.append(link.readlink())
    return out


def _scan_pid(proc_path: str, handles: bool, include_cmdline: bool, prefixes: tuple[str, ...] | None, buckets: tuple[set[str], set[str], set[str]]) -> bool:
    raw_paths, raw_cmdline, raw_tmpdirs = buckets
    blocked = False
    for name in ("cwd", "root"):
        with suppress(OSError):
            if _matches_prefix(target := os.readlink(f"{proc_path}/{name}"), prefixes):
                raw_paths.add(target)
    if handles:
        try:
            with os.scandir(f"{proc_path}/fd") as it:
                for fd in it:
                    with suppress(OSError):
                        if _matches_prefix(target := os.readlink(fd.path), prefixes):
                            raw_paths.add(target)
            raw_paths.update(_mapped_raw(proc_path, prefixes))
        except OSError:
            blocked = True
    if include_cmdline:
        try:
            raw_cmdline.update(_cmdline_raw(proc_path))
        except OSError:
            blocked = True
    try:
        if (tmpdir := _environ_tmpdir(proc_path)) is not None:
            raw_tmpdirs.add(tmpdir)
    except OSError:
        blocked = True
    return blocked


def _resolve_and_expand(buckets: tuple[set[str], set[str], set[str]], prefixes: tuple[str, ...] | None) -> set[Path]:
    raw_paths, raw_cmdline, raw_tmpdirs = buckets
    raw_paths.update(r for v in raw_tmpdirs if _matches_prefix(r := os.path.realpath(v), prefixes))
    raw_paths.update(item for c in raw_cmdline for item in (c, os.path.realpath(c)) if _matches_prefix(item, prefixes))
    paths: set[Path] = set()
    for raw in raw_paths:
        if raw.startswith("/") and (target := Path(raw)) not in paths:
            paths.add(target)
            for parent in target.parents:
                if parent in paths:
                    break
                paths.add(parent)
    return paths


def process_paths_in_use(skip_own_handles: bool = False, unreadable: list[str] | None = None, roots: Sequence[Path] | None = None) -> set[Path]:
    """Take one procfs snapshot of cwd, root, fd, mapped-file, cmdline and TMPDIR paths of the user's processes."""
    if sys.platform != "linux" or ((prefixes := _root_prefixes(roots)) == () and unreadable is None):
        return set()
    getuid = getattr(os, "getuid", None)
    uid, own = (getuid() if getuid is not None else None), str(os.getpid())
    buckets: tuple[set[str], set[str], set[str]] = (set(), set(), set())
    with os.scandir(PROC) as entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            with suppress(OSError):
                if (uid is None or entry.stat(follow_symlinks=False).st_uid == uid) and _scan_pid(entry.path, not (skip_own_handles and entry.name == own), entry.name != own, prefixes, buckets) and unreadable is not None and Path(entry.path).exists():
                    unreadable.append(entry.name)
    return _resolve_and_expand(buckets, prefixes)
