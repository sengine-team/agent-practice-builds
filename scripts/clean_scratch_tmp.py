"""Eligibility rules for named, local temporary directories."""

from __future__ import annotations

import os
import socket
import stat
import subprocess
from dataclasses import dataclass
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
    return canonical.is_relative_to(root) and (disk or canonical != root)


def overlaps_tmp(path: Path) -> bool:
    canonical = path.resolve()
    root = tmp_root()
    return canonical.is_relative_to(root) or root.is_relative_to(canonical)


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


@dataclass(frozen=True)
class HostEvidence:
    """Identity supplied by a trusted issuer outside the candidate tree."""
    host: str
    path: Path
    device: int
    inode: int
    uid: int
    ctime_ns: int


def trusted_evidence(_path: Path) -> HostEvidence | None:
    # No approved issuer yet. Never trust an in-tree marker or an environment override.
    return None


def provenance_reason(path: Path) -> str | None:
    try:
        record = trusted_evidence(path)
        if record is None:
            return "missing-host-provenance"
        if not record.host or record.host != socket.gethostname():
            return "foreign-host-provenance"
        info = path.lstat()
        expected = HostEvidence(record.host, path, info.st_dev, info.st_ino, info.st_uid, info.st_ctime_ns)
        if record != expected or not stat.S_ISDIR(info.st_mode):
            return "changed-host-provenance"
    except (OSError, ValueError):
        return "unreadable-host-provenance"
    return None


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
