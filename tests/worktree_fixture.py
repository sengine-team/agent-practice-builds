from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/copy-build-scratch-env"
ZERO = "0" * 40
SOURCE = "BUILD_SCRATCH_ROOT=/mnt/build-scratch\n"


class WorktreeFixture(unittest.TestCase):
    base: Path
    env: dict[str, str]
    main: Path

    @override
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.env = os.environ | {
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
        self.make_repo(self.base / "main")

    def make_repo(self, path: Path, *init: str) -> None:
        self.main = path
        path.mkdir()
        self.git("init", "-q", "-b", "main", *init)
        (path / "scripts").mkdir()
        (path / "scripts/copy-build-scratch-env").write_bytes(SCRIPT.read_bytes())
        (path / ".gitignore").write_text(".env.just\n")
        (path / ".env.just").write_text(SOURCE)
        self.git("add", "-f", ".gitignore", "scripts")
        self.git("commit", "-q", "-m", "init")
        self.install()

    def git(
        self, *args: str, cwd: Path | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.main,
            env=self.env,
            check=check,
            capture_output=True,
            text=True,
        )

    def install(self) -> None:
        recipe = (ROOT / "justfile").read_text().split("install-worktree-hook:")[1]
        cmd = next(line.split("'")[1] for line in recipe.splitlines() if line.strip().startswith("cmd="))
        self.git("config", "--local", "hook.build-scratch-env.command", cmd)
        self.git("config", "--local", "--replace-all", "hook.build-scratch-env.event", "post-checkout")

    def add(self, name: str = "wt", *options: str) -> subprocess.CompletedProcess[str]:
        return self.git("worktree", "add", "-q", *options, "-b", name, str(self.base / name))

    def plain_worktree(self, name: str = "wt") -> Path:
        """A linked worktree made while the hook is not configured."""
        self.git("config", "--local", "--unset-all", "hook.build-scratch-env.event")
        self.add(name)
        self.install()
        return self.base / name

    def run_script(
        self, cwd: Path, old: str = ZERO, new: str = "1" * 40, flag: str = "1"
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(SCRIPT), old, new, flag],
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def tracked_branch(self, name: str, write: Callable[[Path], object]) -> None:
        self.git("checkout", "-q", "-b", name)
        (self.main / ".env.just").unlink()
        write(self.main / ".env.just")
        self.git("add", "-f", ".env.just")
        self.git("commit", "-q", "-m", name)
        self.git("checkout", "-q", "main")
        (self.main / ".env.just").write_text(SOURCE)
