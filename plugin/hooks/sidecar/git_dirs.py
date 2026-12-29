"""Find a folder's Git worktree and shared Git directory without running git."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


def _resolve_gitdir_to_common(gitdir: Path) -> Path:
    resolved = gitdir.resolve()
    commondir_file = resolved / "commondir"
    if commondir_file.is_file():
        try:
            raw = commondir_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return resolved
        if raw:
            rel = Path(raw)
            return (rel if rel.is_absolute() else resolved / rel).resolve()
    return resolved


def git_worktree_root(start: Path) -> Path | None:
    """Return the enclosing Git worktree root for start, or None."""
    base = start.resolve()
    if base.is_file():
        base = base.parent
    for folder in (base, *base.parents):
        if (folder / ".git").exists():
            return folder
    return None


def _gitdir_pointer(dot_git: Path) -> Path | None:
    """Read the `gitdir:` line that a linked worktree or submodule keeps in its .git file."""
    try:
        first = dot_git.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, UnicodeError, IndexError):
        return None
    raw = first.partition(":")[2].strip() if first.startswith("gitdir:") else ""
    return Path(raw) if raw else None


def _worktree_common_dir(root: Path) -> Path | None:
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git.resolve()
    target = _gitdir_pointer(dot_git) if dot_git.is_file() else None
    return None if target is None else _resolve_gitdir_to_common(target if target.is_absolute() else root / target)


def git_common_dir(start: Path, *, environ: Mapping[str, str] | None = None) -> Path | None:
    """Resolve the shared Git common directory matching git rev-parse --git-common-dir."""
    env = os.environ if environ is None else environ
    for name in ("GIT_COMMON_DIR", "GIT_DIR"):
        if raw := env.get(name, "").strip():
            candidate = Path(raw).expanduser()
            if not candidate.is_dir():
                return None
            return candidate.resolve() if name == "GIT_COMMON_DIR" else _resolve_gitdir_to_common(candidate)
    root = git_worktree_root(start)
    return None if root is None else _worktree_common_dir(root)
