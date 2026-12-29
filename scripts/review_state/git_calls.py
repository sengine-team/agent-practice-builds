"""Run git for the review harness, turning failures into its own error."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from .model import HarnessError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def run_git(repo: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise HarnessError(f"git command failed: {exc}") from exc


def require_git(repo: Path, args: Sequence[str]) -> str:
    proc = run_git(repo, args)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise HarnessError(f"git {' '.join(args)} failed: {detail}")
    return proc.stdout.strip()
