"""Read the kernel's mount table, refusing one that is cut short or malformed."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

MOUNT_TABLE = Path("/proc/self/mountinfo")


def valid_mount_ids(fields: list[str], seen: set[str]) -> bool:
    """Whether the mount ID, parent ID and device number are well formed and the mount ID is new."""
    mount_id, parent_id, device = fields[:3]
    return mount_id.isdecimal() and mount_id not in seen and parent_id.isdecimal() and re.fullmatch(r"[0-9]+:[0-9]+", device) is not None


def valid_mount_point(raw: str) -> bool:
    """Whether raw is absolute and uses only the escapes the kernel writes."""
    return raw.startswith("/") and "\0" not in raw and re.search(r"\\(?!040|011|012|134)", raw) is None


def mount_entry(fields: list[str], seen: set[str]) -> Path:
    complete = len(fields) >= 10 and all(fields) and fields[-4] == "-"
    if not complete or not valid_mount_ids(fields, seen) or not valid_mount_point(fields[4]):
        raise OSError("invalid mount table")
    seen.add(fields[0])
    return Path(fields[4].replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\"))


def mount_points() -> frozenset[Path]:
    if sys.platform != "linux":
        raise OSError("mount inspection unavailable")
    text = os.fsdecode(MOUNT_TABLE.read_bytes())
    if not text.endswith("\n"):
        raise OSError("truncated mount table")
    seen: set[str] = set()
    mounts = frozenset(mount_entry(line.split(" "), seen) for line in text[:-1].split("\n"))
    if Path("/") not in mounts:
        raise OSError("incomplete mount table")
    return mounts
