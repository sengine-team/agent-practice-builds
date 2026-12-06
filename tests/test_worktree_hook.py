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


class WorktreeHookTests(unittest.TestCase):
    base: Path
    env: dict[str, str]
    main: Path

    @override
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.env = os.environ | {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
                                 "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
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

    def git(self, *args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=cwd or self.main, env=self.env, check=check,
                              capture_output=True, text=True)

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

    def run_script(self, cwd: Path, old: str = ZERO, new: str = "1" * 40, flag: str = "1") -> subprocess.CompletedProcess[str]:
        return subprocess.run(["sh", str(SCRIPT), old, new, flag], cwd=cwd, env=self.env,
                              capture_output=True, text=True)

    def tracked_branch(self, name: str, write: Callable[[Path], object]) -> None:
        self.git("checkout", "-q", "-b", name)
        (self.main / ".env.just").unlink()
        write(self.main / ".env.just")
        self.git("add", "-f", ".env.just")
        self.git("commit", "-q", "-m", name)
        self.git("checkout", "-q", "main")
        (self.main / ".env.just").write_text(SOURCE)

    def test_copies_into_new_worktree(self) -> None:
        result = self.add()
        target = self.base / "wt/.env.just"
        self.assertEqual(target.read_text(), SOURCE)
        self.assertIn(f"copied {self.main}/.env.just to {target}", result.stderr)
        self.assertEqual([p.name for p in target.parent.glob(".env.just*")], [".env.just"])

    def test_guard_on_old_id_and_flag(self) -> None:
        wt = self.plain_worktree()
        for old, flag in ((ZERO, "0"), ("1" + "0" * 39, "1"), ("0" * 39, "1")):
            with self.subTest(old=old, flag=flag):
                result = self.run_script(wt, old=old, flag=flag)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertFalse((wt / ".env.just").exists())
        result = self.run_script(wt, old="0" * 64)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((wt / ".env.just").read_text(), SOURCE)

    def test_does_not_overwrite_tracked_file(self) -> None:
        self.tracked_branch("tracked", lambda p: p.write_text("mine\n"))
        self.git("worktree", "add", "-q", str(self.base / "wt"), "tracked")
        self.assertEqual((self.base / "wt/.env.just").read_text(), "mine\n")

    def test_symlink_targets_are_left_alone(self) -> None:
        (self.base / "real").write_text("real\n")
        for kind, link in (("dangling", self.base / "missing"), ("file", self.base / "real")):
            with self.subTest(kind=kind):
                self.tracked_branch(kind, lambda p, link=link: p.symlink_to(link))
                self.git("worktree", "add", "-q", str(self.base / kind), kind)
                target = self.base / kind / ".env.just"
                self.assertEqual(str(target.readlink()), str(link))
                self.assertEqual((self.base / "real").read_text(), "real\n")
                self.assertFalse((self.base / "missing").exists())

    def test_symlinked_source_is_refused(self) -> None:
        (self.base / "real").write_text("real\n")
        (self.main / ".env.just").unlink()
        (self.main / ".env.just").symlink_to(self.base / "real")
        self.add()
        self.assertFalse((self.base / "wt/.env.just").exists())

    def test_skipped_when_not_ignored(self) -> None:
        (self.main / ".gitignore").write_text("")
        self.git("commit", "-q", "-am", "unignore")
        result = self.add()
        self.assertFalse((self.base / "wt/.env.just").exists())
        self.assertIn("not ignored", result.stderr)

    def test_normal_checkout_in_main_is_a_no_op(self) -> None:
        self.git("checkout", "-q", "-b", "other")
        for old, flag in ((ZERO, "1"), ("1" * 40, "1")):
            result = self.run_script(self.main, old=old, flag=flag)
            self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_missing_source_is_a_no_op(self) -> None:
        (self.main / ".env.just").unlink()
        self.assertEqual(self.add().returncode, 0)
        self.assertFalse((self.base / "wt/.env.just").exists())

    def test_missing_script_does_not_fail_worktree_add(self) -> None:
        (self.main / "scripts/copy-build-scratch-env").unlink()
        self.assertEqual(self.add().returncode, 0)
        self.assertFalse((self.base / "wt/.env.just").exists())

    def test_separate_git_dir_is_a_safe_no_op(self) -> None:
        # git lists the git directory, not the checkout, as the main worktree.
        self.make_repo(self.base / "sep", f"--separate-git-dir={self.base / 'gitdir'}")
        self.assertEqual(self.add("sepwt").returncode, 0)
        self.assertFalse((self.base / "sepwt/.env.just").exists())

    def test_paths_with_spaces(self) -> None:
        self.make_repo(self.base / "my main")
        self.git("worktree", "add", "-q", "-b", "b", str(self.base / "my wt"))
        self.assertEqual((self.base / "my wt/.env.just").read_text(), SOURCE)

    def test_no_checkout_runs_no_hook(self) -> None:
        self.add("wt", "--no-checkout")
        self.assertFalse((self.base / "wt/.env.just").exists())

    def test_install_twice_keeps_one_event(self) -> None:
        self.install()
        events = self.git("config", "--local", "--get-all", "hook.build-scratch-env.event").stdout.split()
        self.assertEqual(events, ["post-checkout"])
