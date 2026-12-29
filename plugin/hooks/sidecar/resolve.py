"""Find the sidecar for a folder: flag, environment, Git pointer, sidecar.toml, then agent-ops config."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from .agent_ops import agent_ops_sidecars, matches_upstream
from .context import (
    SIDECAR_TOML,
    SidecarContext,
    context_from_sidecar_dir,
    read_sidecar_toml,
)
from .errors import SidecarError
from .git_dirs import git_common_dir, git_worktree_root

if TYPE_CHECKING:
    from collections.abc import Mapping

SIDECAR_ENV = "AGENT_PRACTICE_SIDECAR"
POINTER_REL = Path("info") / "agent-practice-sidecar"


def _read_git_pointer(start: Path, env: Mapping[str, str]) -> Path | None:
    common = git_common_dir(start, environ=env)
    if common is None:
        return None
    pointer = common / POINTER_REL
    if not pointer.is_file():
        return None
    try:
        lines = pointer.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise SidecarError(f"cannot read sidecar pointer {pointer}: {exc}") from exc
    for raw in lines:
        cleaned = raw.strip()
        if cleaned and not cleaned.startswith("#"):
            target = Path(cleaned).expanduser()
            return target if target.is_absolute() else common.parent / target
    return None


def _find_sidecar_toml_ancestor(start: Path) -> Path | None:
    base = start.resolve()
    if base.is_file():
        base = base.parent
    for folder in (base, *base.parents):
        if (folder / SIDECAR_TOML).is_file():
            return folder
    return None


def _named_sidecar(start: Path, explicit: Path | str | None, env: Mapping[str, str]) -> SidecarContext | None:
    """Use the sidecar named by the flag, the environment or the Git pointer, in that order."""
    if explicit is not None:
        raw = str(explicit).strip()
        if not raw:
            raise SidecarError("sidecar directory is empty")
        return context_from_sidecar_dir(Path(raw).expanduser().resolve(), start, "flag", env)
    env_val = env.get(SIDECAR_ENV, "").strip()
    if env_val:
        return context_from_sidecar_dir(Path(env_val).expanduser().resolve(), start, "env", env)
    pointer_target = _read_git_pointer(start, env)
    return None if pointer_target is None else context_from_sidecar_dir(pointer_target, start, "git-pointer", env)


def _enclosing_sidecar(start: Path) -> SidecarContext | None:
    """Use the sidecar.toml in start or a folder above it."""
    sidecar_dir = _find_sidecar_toml_ancestor(start)
    if sidecar_dir is None:
        return None
    toml_app, test_paths = read_sidecar_toml(sidecar_dir)
    if toml_app is None:
        raise SidecarError(f"missing app_root in {sidecar_dir / SIDECAR_TOML}")
    return SidecarContext(sidecar_dir.resolve(), toml_app, "sidecar-toml", test_paths)


def _configured_sidecar(start: Path, env: Mapping[str, str], agent_ops_config: Path | None) -> SidecarContext | None:
    """Use the first agent-ops [sidecars.NAME] table whose repo holds start."""
    for repo_path, sc_dir, explicit_dir in agent_ops_sidecars(env, agent_ops_config):
        if matches_upstream(start, repo_path, env):
            if not explicit_dir and not sc_dir.exists():
                return None
            fallback = git_worktree_root(start) or repo_path.resolve()
            return context_from_sidecar_dir(sc_dir, start, "agent-ops-config", env, fallback_app=fallback)
    return None


def resolve_sidecar(
    start: Path,
    explicit: Path | str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    agent_ops_config: Path | None = None,
) -> SidecarContext | None:
    """Resolve a sidecar directory using the 4-tier unified cross-suite contract."""
    env = os.environ if environ is None else environ
    return _named_sidecar(start, explicit, env) or _enclosing_sidecar(start) or _configured_sidecar(start, env, agent_ops_config)
