"""Recognise the shared temp root under any name, so cleanup never deletes in it."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .mount_table import MOUNT_TABLE

TMP_ROOT = Path("/tmp")


def is_tmp_root(path: Path) -> bool:
    """Whether a resolved path is the shared temp root itself."""
    return path == TMP_ROOT.resolve()


def invalid_root(path: Path | None, *, disk: bool) -> bool:
    if path is None:
        return False
    canonical, root = path.resolve(), TMP_ROOT.resolve()
    return disk if canonical == root else canonical.is_relative_to(root) or aliases_tmp(canonical, root, containing=False)


def overlaps_tmp(path: Path) -> bool:
    canonical = path.resolve()
    root = TMP_ROOT.resolve()
    return canonical.is_relative_to(root) or root.is_relative_to(canonical) or aliases_tmp(canonical, root, containing=True)


def aliases_tmp(path: Path, root: Path, *, containing: bool) -> bool:
    """Whether path reaches the temp root's files under another name; unreadable identity counts as yes."""
    try:
        anchor, _ = root.stat(), path.stat()
    except FileNotFoundError:
        return False  # No temp root to protect, as on Windows, or nothing at path to delete.
    except OSError:
        return True
    try:
        if any(os.path.samestat(part.stat(), anchor) for part in (path, *path.parents)):
            return True
        if sys.platform != "linux":
            return False
        (device, place), (tmp_device, tmp_place) = filesystem_place(path), filesystem_place(root)
    except (OSError, ValueError):
        return True
    return device == tmp_device and (place.is_relative_to(tmp_place) or (containing and tmp_place.is_relative_to(place)))


def filesystem_place(path: Path) -> tuple[str, Path]:
    """Return the filesystem and the position inside it, which are the same through every bind mount."""
    handle = os.open(path, os.O_PATH | os.O_CLOEXEC)
    try:
        mount_id = re.findall(r"^mnt_id:\s*(\d+)$", Path(f"/proc/self/fdinfo/{handle}").read_text(encoding="ascii"), re.MULTILINE)
    finally:
        os.close(handle)
    for line in os.fsdecode(MOUNT_TABLE.read_bytes()).split("\n"):
        fields = line.split(" ")
        if fields[:1] == mount_id:
            source, target = (re.sub(r"\\([0-7]{3})", lambda code: chr(int(code[1], 8)), field) for field in fields[3:5])
            return fields[2], Path(source) / path.relative_to(target)
    raise OSError("mount not found")
