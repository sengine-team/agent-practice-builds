"""Find a sidecar that a copy without the plugin cannot read, so the copy refuses to skip it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Iterator


def _git_common_dir(folder: Path, env: dict[str, str]) -> Path | None:
    """Return the shared Git directory, or None outside Git. Raise OSError when git cannot tell."""
    named = env.get("GIT_DIR") or env.get("GIT_COMMON_DIR")
    if not named and not any((base / ".git").exists() for base in (folder, *folder.parents)):
        return None
    command = ["git", "-C", str(folder), "rev-parse", "--git-common-dir"]
    found = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    if found.returncode != 0:
        raise OSError(f"git cannot find the Git directory of {folder}: {found.stderr.strip()}")
    return (folder / found.stdout.removesuffix("\n")).resolve()


def _tables(data: dict[str, object], prefix: str = "") -> Iterator[tuple[str, dict[str, object]]]:
    yield prefix, data
    for key, value in data.items():
        if isinstance(value, dict):
            yield from _tables(cast("dict[str, object]", value), f"{prefix}.{key}" if prefix else key)


def _registered_repo(section: str, table: dict[str, object]) -> Path | None:
    """Return the repo of a [sidecars.NAME] table whose sidecar folder is named or already exists."""
    repo, folder = table.get("repo"), table.get("dir")
    if not section.startswith("sidecars.") or not isinstance(repo, str) or not repo.strip():
        return None
    state = Path(os.environ.get("XDG_STATE_HOME", "").strip() or Path.home() / ".local/state") / "agent-ops/sidecars"
    named = isinstance(folder, str) and folder.strip()
    root = Path(repo.strip()).expanduser().resolve()
    return root if root.is_dir() and (named or (state / section.partition(".")[2]).exists()) else None


def _agent_ops_names(config: Path, start: Path, common: Path | None) -> bool:
    """Say whether a [sidecars.NAME] table in the agent-ops config covers start."""
    text = config.read_text(encoding="utf-8")
    if sys.version_info < (3, 11):
        return "sidecars" in text
    import tomllib

    try:
        repos = [_registered_repo(section, table) for section, table in _tables(tomllib.loads(text))]
    except tomllib.TOMLDecodeError:
        return False
    clean = {key: value for key, value in os.environ.items() if key not in {"GIT_DIR", "GIT_COMMON_DIR"}}
    return any(root in (start, *start.parents) or (common is not None and _git_common_dir(root, clean) == common) for root in repos if root)


def _names_a_folder(pointer: Path) -> bool:
    lines = pointer.read_text(encoding="utf-8").splitlines() if pointer.is_file() else []
    return any(line.strip() and not line.strip().startswith("#") for line in lines)


def unread_sidecar(start: Path, named: Path | None) -> str | None:
    """Return where a sidecar for start is set up, checking each place the plugin reads."""
    if named is not None or os.environ.get("AGENT_PRACTICE_SIDECAR", "").strip():
        return "--sidecar" if named is not None else "AGENT_PRACTICE_SIDECAR"
    config = Path(os.environ.get("XDG_CONFIG_HOME", "").strip() or Path.home() / ".config") / "agent-ops/config.toml"
    try:
        common = _git_common_dir(start, dict(os.environ))
        if common is not None and _names_a_folder(common / "info/agent-practice-sidecar"):
            return str(common / "info/agent-practice-sidecar")
        found = [folder / "sidecar.toml" for folder in (start, *start.parents) if (folder / "sidecar.toml").is_file()]
        if not found and config.is_file() and _agent_ops_names(config, start, common):
            found = [config]
    except (OSError, UnicodeError) as exc:
        return f"a place that cannot be read ({exc})"
    return str(found[0]) if found else None
