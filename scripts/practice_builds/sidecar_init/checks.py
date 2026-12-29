"""Check the upstream and sidecar folders before anything is written."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

SIDECAR_TOML = "sidecar.toml"
SAFE_PROJECT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class SidecarInitError(Exception):
    """Raised when sidecar initialization preconditions fail."""


def sanitize_project(raw: str | None, sidecar_dir: Path) -> str:
    if raw is not None:
        if not raw or "/" in raw or "\\" in raw or not SAFE_PROJECT_RE.match(raw):
            raise SidecarInitError(f"invalid --project-name (use letters, digits, '.', '_' or '-'): {raw!r}")
        return raw
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", sidecar_dir.name).strip("-.")
    return cleaned or "sidecar-build"


def _git_common_dir_via_git(upstream: Path) -> Path:
    try:
        proc = subprocess.run(
            ["git", "-C", str(upstream), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise SidecarInitError(f"git is required to resolve --git-common-dir: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        raise SidecarInitError(f"APP_ROOT is not a git repository: {upstream}")
    raw = Path(proc.stdout.strip())
    return (raw if raw.is_absolute() else upstream / raw).resolve()


def _check_clean_upstream(upstream: Path) -> None:
    proc = subprocess.run(
        ["git", "-C", str(upstream), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SidecarInitError(f"git status failed for APP_ROOT: {upstream}")
    if proc.stdout.strip():
        raise SidecarInitError(f"upstream repository is dirty: {upstream}")


def detect_test_cmd(upstream: Path) -> tuple[str, bool]:
    if (upstream / "pyproject.toml").is_file() or (upstream / "pytest.ini").is_file():
        return "python3 -m pytest", True
    if (upstream / "Cargo.toml").is_file():
        return "cargo test", False
    if (upstream / "package.json").is_file():
        return "npm test", False
    if (upstream / "go.mod").is_file():
        return "go test ./...", False
    tests_dir = upstream / "tests"
    if tests_dir.is_dir() and any(tests_dir.glob("test_*.py")):
        return "python3 -B -m unittest discover -s tests", False
    return 'test -d "$APP_ROOT"', False


def validate_paths(upstream_arg: Path, sidecar_arg: Path, require_clean: bool, force: bool) -> tuple[Path, Path, Path]:
    if not str(upstream_arg).strip():
        raise SidecarInitError("missing APP_ROOT")
    upstream_exp = upstream_arg.expanduser()
    if not upstream_exp.exists():
        raise SidecarInitError(f"missing APP_ROOT: {upstream_arg}")
    if not upstream_exp.is_dir():
        raise SidecarInitError(f"APP_ROOT is not a directory: {upstream_arg}")
    upstream = upstream_exp.resolve()
    common_dir = _git_common_dir_via_git(upstream)
    sidecar = sidecar_arg.expanduser().resolve()
    if sidecar.exists() and not sidecar.is_dir():
        raise SidecarInitError(f"sidecar_dir is not a directory: {sidecar_arg}")
    if sidecar == upstream or upstream in sidecar.parents:
        raise SidecarInitError(f"sidecar_dir must be outside APP_ROOT: {sidecar_arg}")
    if sidecar in upstream.parents:
        raise SidecarInitError(f"sidecar_dir must not enclose APP_ROOT: {sidecar_arg}")
    if require_clean:
        _check_clean_upstream(upstream)
    if not force:
        for existing in (sidecar / SIDECAR_TOML, sidecar / "justfile"):
            if existing.exists():
                raise SidecarInitError(f"sidecar already initialized (pass --force to overwrite): {existing}")
    return upstream, sidecar, common_dir
