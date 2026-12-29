"""Find the justfile, local or in the sidecar, that owns a folder's checks."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .errors import SidecarError
from .git_dirs import git_worktree_root
from .resolve import resolve_sidecar

if TYPE_CHECKING:
    from pathlib import Path

JUSTFILE_NAMES = ("justfile", "Justfile", ".justfile")


def find_justfile(folder: Path) -> Path | None:
    """Return the first justfile in folder, or None."""
    return next((folder / name for name in JUSTFILE_NAMES if (folder / name).is_file()), None)


def _local_justfile(cwd: Path, walk: bool) -> tuple[Path | None, bool]:
    resolved = cwd.resolve()
    direct = find_justfile(resolved)
    if direct is not None:
        return direct, True
    stop = git_worktree_root(resolved)
    if stop is not None and resolved == stop:
        return None, False
    parents: list[Path] = []
    for folder in resolved.parents:
        parents.append(folder)
        if stop is not None and folder == stop:
            break
    ancestor = next((found for folder in parents if (found := find_justfile(folder)) is not None), None)
    if walk:
        return ancestor, ancestor is not None
    return None, ancestor is not None


@dataclass(frozen=True, slots=True)
class JustTarget:
    """Resolved local or sidecar justfile used by the PreToolUse hook."""

    path: Path
    text: str
    is_sidecar: bool

    def gate_redirect(self) -> str:
        # Forward slashes keep POSIX quoting from wrapping Windows paths; just accepts them everywhere.
        if self.is_sidecar:
            jf = shlex.quote(self.path.as_posix())
            return f"Run just --justfile {jf} test or just --justfile {jf} ci; prefix a targeted run with wait-for-cpu."
        return "Run just test or just ci; prefix a targeted run with wait-for-cpu."

    def reminder_message(self, recipe: str, tail: list[str]) -> str:
        cmd = ["just", "--justfile", self.path.as_posix(), recipe, *tail] if self.is_sidecar else ["just", recipe, *tail]
        return "Use the project's scratch settings with " + shlex.join(cmd)


def _owning_justfile(cwd: Path, walk: bool) -> tuple[Path | None, bool]:
    """Return the justfile for cwd and whether it belongs to a sidecar."""
    local, owned = _local_justfile(cwd, walk)
    if local is not None or owned:
        return local, False
    try:
        ctx = resolve_sidecar(cwd)
    except (SidecarError, OSError, UnicodeError):
        return None, True
    return (None if ctx is None else find_justfile(ctx.sidecar_root)), True


def just_target(cwd: Path, walk: bool = False) -> JustTarget | None:
    """Return the local or resolved sidecar JustTarget for cwd."""
    path, is_sidecar = _owning_justfile(cwd, walk)
    if path is None:
        return None
    try:
        return JustTarget(path, path.read_text(encoding="utf-8"), is_sidecar)
    except (OSError, UnicodeError):
        return None
