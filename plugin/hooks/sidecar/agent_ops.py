"""Read the sidecars that the agent-ops config names, and match a folder to one."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .errors import SidecarError
from .git_dirs import git_common_dir
from .toml_text import parse_simple_toml

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .toml_text import TomlMap


def _xdg_dir(env: Mapping[str, str], name: str, fallback: str) -> Path:
    raw = env.get(name, "").strip()
    return Path(raw) if raw else Path.home() / fallback


def _sidecar_entry(section: str, values: TomlMap, state_base: Path) -> tuple[Path, Path, bool] | None:
    """Read one [sidecars.NAME] table as (repo, sidecar folder, whether the folder was named)."""
    if not section.startswith("sidecars."):
        return None
    name = section.partition(".")[2].strip().strip('"').strip("'")
    repo, folder = values.get("repo"), values.get("dir")
    if not name or not isinstance(repo, str) or not repo.strip():
        return None
    named = folder.strip() if isinstance(folder, str) else ""
    return Path(repo.strip()).expanduser(), Path(named).expanduser() if named else state_base / name, bool(named)


def agent_ops_sidecars(env: Mapping[str, str], config_override: Path | None) -> list[tuple[Path, Path, bool]]:
    cfg = config_override or _xdg_dir(env, "XDG_CONFIG_HOME", ".config") / "agent-ops" / "config.toml"
    if not cfg.is_file():
        return []
    try:
        _, tables = parse_simple_toml(cfg.read_text(encoding="utf-8"), cfg)
    except (OSError, UnicodeError, SidecarError):
        return []
    state_base = _xdg_dir(env, "XDG_STATE_HOME", ".local/state") / "agent-ops" / "sidecars"
    entries = (_sidecar_entry(section, values, state_base) for section, values in tables.items())
    return [entry for entry in entries if entry is not None]


def matches_upstream(start: Path, repo_path: Path, env: Mapping[str, str]) -> bool:
    if not repo_path.exists():
        return False
    resolved_start = start.resolve()
    resolved_repo = repo_path.resolve()
    if resolved_start == resolved_repo or resolved_repo in resolved_start.parents:
        return True
    start_common = git_common_dir(resolved_start, environ=env)
    return start_common is not None and start_common == git_common_dir(resolved_repo, environ={})
