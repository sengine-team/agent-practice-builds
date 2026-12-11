from __future__ import annotations

import unittest

if __package__:
    from .worktree_fixture import SOURCE, ZERO, WorktreeFixture
else:
    from worktree_fixture import SOURCE, ZERO, WorktreeFixture


class WorktreeGuardTests(WorktreeFixture):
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

    def test_no_checkout_runs_no_hook(self) -> None:
        self.add("wt", "--no-checkout")
        self.assertFalse((self.base / "wt/.env.just").exists())


if __name__ == "__main__":
    unittest.main()
