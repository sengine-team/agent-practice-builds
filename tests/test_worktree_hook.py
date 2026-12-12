from __future__ import annotations

import subprocess
import unittest

if __package__:
    from .worktree_fixture import SOURCE, WorktreeFixture
else:
    from worktree_fixture import SOURCE, WorktreeFixture


class WorktreeCopyTests(WorktreeFixture):
    def test_copies_into_new_worktree(self) -> None:
        result = self.add()
        target = self.base / "wt/.env.just"
        self.assertEqual(target.read_text(), SOURCE)
        base = subprocess.check_output(["sh", "-c", "pwd -P"], cwd=self.base, env=self.env, text=True).strip()
        self.assertIn(f"copied {base}/main/.env.just to {base}/wt/.env.just", result.stderr)
        self.assertEqual([p.name for p in target.parent.glob(".env.just*")], [".env.just"])

    def test_paths_with_spaces(self) -> None:
        self.make_repo(self.base / "my main")
        self.git("worktree", "add", "-q", "-b", "b", str(self.base / "my wt"))
        self.assertEqual((self.base / "my wt/.env.just").read_text(), SOURCE)

    def test_install_twice_keeps_one_event(self) -> None:
        self.install()
        events = self.git("config", "--local", "--get-all", "hook.build-scratch-env.event").stdout.split()
        self.assertEqual(events, ["post-checkout"])


if __name__ == "__main__":
    unittest.main()
