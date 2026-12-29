"""Find feature docs, inside the sidecar's allowed roots when there is one."""

from __future__ import annotations

import sys
from pathlib import Path

from .parsing import parse_frontmatter_kind
from .unread_sidecar import unread_sidecar

PLUGIN_DIR = Path(__file__).resolve().parents[2] / "plugin"


def _feature_files_in_dir(directory: Path) -> list[Path]:
    return [
        child
        for child in sorted(directory.rglob("*.md"))
        if parse_frontmatter_kind(child.read_text(encoding="utf-8")) == "feature"
    ]


def load_sidecar_verify(repo_root_arg: str, sidecar_arg: Path | None) -> tuple[Path, Path, Path | None]:
    """Return the app, features and sidecar roots; a copy without the plugin refuses a sidecar."""
    if not (PLUGIN_DIR / "hooks/builds_sidecar.py").is_file():
        base = Path(repo_root_arg).resolve()
        if (source := unread_sidecar(base, sidecar_arg)) is not None:
            raise FileNotFoundError(f"nothing was checked: the sidecar set by {source} needs plugin/hooks/builds_sidecar.py, which is not in {PLUGIN_DIR.parent}")
        return base, base, None
    if str(PLUGIN_DIR) not in sys.path:
        sys.path.insert(0, str(PLUGIN_DIR))
    from hooks.builds_sidecar import resolve_verify_roots

    return resolve_verify_roots(repo_root_arg, sidecar_arg)


def _check_sidecar_path(candidate: Path, allowed: tuple[Path, Path]) -> Path:
    if str(PLUGIN_DIR) not in sys.path:
        sys.path.insert(0, str(PLUGIN_DIR))
    from hooks.builds_sidecar import ensure_within_roots

    return ensure_within_roots(candidate, allowed, "feature path")


def _docs_under(folder: Path, allowed_roots: tuple[Path, Path] | None) -> list[Path]:
    files = _feature_files_in_dir(folder)
    return files if allowed_roots is None else [_check_sidecar_path(item, allowed_roots) for item in files]


def _docs_at(raw: str, repo_root: Path, allowed_roots: tuple[Path, Path] | None) -> list[Path]:
    """Return the docs one path argument names: a file, or every doc in a folder."""
    candidate = Path(raw) if Path(raw).is_absolute() else (repo_root / raw).resolve()
    if allowed_roots is not None:
        _check_sidecar_path(candidate, allowed_roots)
    if candidate.is_dir():
        return _docs_under(candidate, allowed_roots)
    if not candidate.is_file():
        raise FileNotFoundError(f"path not found: {raw}")
    return [candidate]


def discover_feature_files(targets: list[str], repo_root: Path, features_dir: str, allowed_roots: tuple[Path, Path] | None = None) -> list[Path]:
    if targets:
        return [doc for raw in targets for doc in _docs_at(raw, repo_root, allowed_roots)]
    base = (repo_root / features_dir).resolve()
    if allowed_roots is not None:
        _check_sidecar_path(base, allowed_roots)
    return _docs_under(base, allowed_roots) if base.is_dir() else []
