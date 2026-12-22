"""Eligibility rules for named, local temporary directories."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

TMP_ROOT = Path("/tmp")
ENTRY_NAMES = frozenset({"xdg_config_home", "xdg_state_home", "blocked-bin", "agent_ops_tmp_root"})
MIN_IDLE = 3600.0


def tmp_root() -> Path:
    return TMP_ROOT.resolve()


def invalid_root(path: Path | None, *, disk: bool) -> bool:
    if path is None:
        return False
    canonical, root = path.resolve(), tmp_root()
    return disk if canonical == root else canonical.is_relative_to(root) or aliases_tmp(canonical, root, containing=False)


def overlaps_tmp(path: Path) -> bool:
    canonical = path.resolve()
    root = tmp_root()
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
    for line in os.fsdecode(Path("/proc/self/mountinfo").read_bytes()).split("\n"):
        fields = line.split(" ")
        if fields[:1] == mount_id:
            source, target = (re.sub(r"\\([0-7]{3})", lambda code: chr(int(code[1], 8)), field) for field in fields[3:5])
            return fields[2], Path(source) / path.relative_to(target)
    raise OSError("mount not found")


def candidate_reason(path: Path) -> str | None:
    if path.parent != tmp_root() or not path.name.startswith(("aoci.", "aobase.")):
        return "not-allowed"
    try:
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            return "not-real-directory"
        if info.st_uid != approved_uid():
            return "not-owned-by-user"
        if stat.S_IMODE(info.st_mode) != 0o700:
            return "wrong-mode"
        if any(entry.name not in ENTRY_NAMES and not entry.name.startswith("test_") for entry in path.iterdir()):
            return "unexpected-top-level-entry"
    except OSError:
        return "unreadable-temp-evidence"
    return None


def approved_uid() -> int:
    return os.geteuid()


def provenance_reason(_path: Path) -> str | None:
    # Nothing records who made these directories, so all are kept. Never trust an in-tree marker or an environment override.
    return "named-temp-deletion-disabled"


def local_remote(value: bytes, base: Path, candidate: Path) -> bool:
    raw = os.fsdecode(value)
    if not raw or ":" in raw or raw.startswith(("~", "//")):
        return False
    target = (base / raw).resolve(strict=True)
    return target.is_relative_to(candidate)


def read_config(config: Path) -> list[bytes]:
    if not stat.S_ISREG(config.lstat().st_mode):
        raise ValueError("Git config is not a regular file")
    result = subprocess.run(
        ["git", "config", "--file", str(config), "--no-includes", "--null", "--list"],
        env={"PATH": os.environ.get("PATH", os.defpath), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull},
        capture_output=True,
        check=True,
        timeout=3,
    )
    if not result.stdout:
        return []
    if not result.stdout.endswith(b"\0"):
        raise ValueError("Git config output is missing its record terminator")
    return result.stdout[:-1].split(b"\0")


def config_reason(record: bytes, base: Path, candidate: Path) -> str | None:
    key, _, value = record.partition(b"\n")
    if not key or b"." not in key:
        return "unreadable-git-evidence"
    if key.startswith((b"include.", b"includeif.", b"url.", b"extensions.")) or key == b"core.worktree":
        return "git-config-indirection"
    if key.startswith(b"remote."):
        if key.endswith(b".vcs"):
            return "git-config-indirection"
        if key.endswith((b".url", b".pushurl")) and not local_remote(value, base, candidate):
            return "outside-git-remote"
    return None


def remote_reason(candidate: Path, repositories: tuple[Path, ...]) -> str | None:
    try:
        for metadata in repositories:
            if not stat.S_ISDIR(metadata.lstat().st_mode):
                return "git-metadata-indirection"
            indirect = {"commondir", "config.worktree", "gitdir", "remotes", "branches"}
            if any(entry.name in indirect for entry in metadata.iterdir()):
                return "git-metadata-indirection"
            base = metadata.parent if metadata.name == ".git" else metadata
            for record in read_config(metadata / "config"):
                reason = config_reason(record, base, candidate)
                if reason is not None:
                    return reason
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        return "unreadable-git-evidence"
    return None
