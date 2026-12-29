"""Build a sidecar context from one sidecar directory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .errors import SidecarError
from .git_dirs import git_common_dir, git_worktree_root
from .toml_text import parse_simple_toml

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Literal

    SidecarSource = Literal["flag", "env", "git-pointer", "sidecar-toml", "agent-ops-config"]

SIDECAR_TOML = "sidecar.toml"


@dataclass(frozen=True, slots=True)
class SidecarContext:
    """Resolved sidecar directory paired with its upstream APP_ROOT."""

    sidecar_root: Path
    app_root: Path
    source: SidecarSource
    test_paths: tuple[str, ...] = ()


def _require_dir(path: Path, label: str) -> Path:
    if not path.exists() or not path.is_dir():
        raise SidecarError(f"{label} is not a readable directory: {path}")
    try:
        next(path.iterdir(), None)
    except OSError as exc:
        raise SidecarError(f"{label} is not a readable directory: {path} ({exc})") from exc
    return path.resolve()


def read_sidecar_toml(sidecar_dir: Path) -> tuple[Path | None, tuple[str, ...]]:
    """Read optional app_root and test_paths from sidecar.toml."""
    toml_path = sidecar_dir / SIDECAR_TOML
    if not toml_path.is_file():
        return None, ()
    try:
        top, tables = parse_simple_toml(toml_path.read_text(encoding="utf-8"), toml_path, strict=True)
    except (OSError, UnicodeError) as exc:
        raise SidecarError(f"cannot read {toml_path}: {exc}") from exc
    sidecar_table = tables.get("sidecar", {})
    raw_app = top.get("app_root", sidecar_table.get("app_root"))
    app_root: Path | None = None
    if raw_app is not None:
        if not isinstance(raw_app, str) or not raw_app.strip():
            raise SidecarError(f"missing app_root in {toml_path}")
        candidate = Path(raw_app.strip()).expanduser()
        if not candidate.is_absolute():
            candidate = sidecar_dir / candidate
        app_root = _require_dir(candidate, "APP_ROOT")
    raw_tests = top.get("test_paths", sidecar_table.get("test_paths"))
    test_paths = raw_tests if isinstance(raw_tests, tuple) else ()
    return app_root, test_paths


def _active_worktree_if_shared(start: Path, toml_app: Path, env: Mapping[str, str]) -> Path:
    start_wt = git_worktree_root(start)
    if start_wt is None or start_wt == toml_app:
        return toml_app
    start_common = git_common_dir(start_wt, environ=env)
    app_common = git_common_dir(toml_app, environ={})
    if start_common is not None and start_common == app_common:
        return start_wt
    return toml_app


def context_from_sidecar_dir(
    sidecar_dir: Path,
    start: Path,
    source: SidecarSource,
    env: Mapping[str, str],
    fallback_app: Path | None = None,
) -> SidecarContext:
    resolved_sidecar = _require_dir(sidecar_dir, "sidecar directory")
    toml_app, test_paths = read_sidecar_toml(resolved_sidecar)
    if toml_app is not None:
        effective_app = _active_worktree_if_shared(start, toml_app, env)
        return SidecarContext(resolved_sidecar, effective_app, source, test_paths)
    default_app = fallback_app or git_worktree_root(start) or start.resolve()
    return SidecarContext(resolved_sidecar, _require_dir(default_app, "APP_ROOT"), source, test_paths)
