from __future__ import annotations

import os
import subprocess
import unittest
from unittest import mock

from scripts import clean_scratch, clean_scratch_config, clean_scratch_tmp

if __package__:
    from .clean_scratch_fixture import CleanScratchCase, write_toml
else:
    from clean_scratch_fixture import CleanScratchCase, write_toml


@unittest.skipUnless(os.name == "posix", "requires POSIX mode bits")
class NamedTempTests(CleanScratchCase):
    def test_structural_predicates(self) -> None:
        first, second = self.fast / "aoci.one", self.fast / "aobase.two"
        for candidate in (first, second):
            candidate.mkdir(mode=0o700)
            (candidate / "test_repository").mkdir()
            (candidate / "xdg_config_home").mkdir()
        link = self.fast / "aoci.link"
        link.symlink_to(first)
        nested = first / "test_repository" / "aobase.nested"
        nested.mkdir()
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast):
            with mock.patch.object(clean_scratch_tmp, "approved_uid", return_value=first.stat().st_uid + 1):
                self.assertEqual(clean_scratch_tmp.candidate_reason(first), "not-owned-by-user")
            with mock.patch.object(clean_scratch_tmp, "approved_uid", return_value=first.stat().st_uid):
                for candidate in (first, second):
                    self.assertIsNone(clean_scratch_tmp.candidate_reason(candidate))
                self.assertEqual(clean_scratch_tmp.candidate_reason(link), "not-real-directory")
                self.assertEqual(clean_scratch_tmp.candidate_reason(nested), "not-allowed")
                for mode in (0o755, 0o4700):
                    first.chmod(mode)
                    self.assertEqual(clean_scratch_tmp.candidate_reason(first), "wrong-mode")
                first.chmod(0o700)
                (first / "unexpected").touch()
                self.assertEqual(clean_scratch_tmp.candidate_reason(first), "unexpected-top-level-entry")

    def test_git_local_config(self) -> None:
        tree = self.fast / "aoci.git"
        worktree, bare = tree / "test_worktree", tree / "test_bare"
        metadata = worktree / ".git"
        metadata.mkdir(parents=True)
        bare.mkdir()
        (bare / "HEAD").touch()
        (bare / "config").write_text("[core]\n bare = true\n", encoding="utf-8")
        config = metadata / "config"
        for value, reason in (
            ("", None),
            ('[remote "origin"]\n url = ../test_bare\n', None),
            (f'[remote "origin"]\n url = {bare}\n', None),
            (f'[remote "origin"]\n url = {self.disk}\n', "outside-git-remote"),
            (f'[remote "origin"]\n url = ../test_bare\n pushurl = {self.disk}\n', "outside-git-remote"),
            ('[remote "origin"]\n url = https://example.invalid/repo\n', "outside-git-remote"),
            ('[remote "origin"]\n url = ext::command\n', "outside-git-remote"),
            ("[include]\n path = elsewhere\n", "git-config-indirection"),
            ('[url "/other"]\n insteadOf = ../test_bare\n', "git-config-indirection"),
            ("[broken", "unreadable-git-evidence"),
        ):
            with self.subTest(value=value):
                config.write_text(value, encoding="utf-8")
                self.assertEqual(clean_scratch_tmp.remote_reason(tree, (metadata, bare)), reason)
        config.unlink()
        config.symlink_to(bare / "config")
        self.assertEqual(clean_scratch_tmp.remote_reason(tree, (metadata, bare)), "unreadable-git-evidence")
        with mock.patch.object(clean_scratch_tmp.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 3)):
            self.assertEqual(clean_scratch_tmp.remote_reason(tree, (bare,)), "unreadable-git-evidence")

    def test_root_preflight_before_either_profile_or_owner(self) -> None:
        candidate = self.stale_dir(self.disk, "normal")
        nested = self.fast / "nested"
        nested.mkdir()
        alias = self.root / "tmp-alias"
        alias.symlink_to(nested)
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast), mock.patch("sys.stderr"):
            for args in (("--dry-run",), ("--apply",), ("--apply", "--owner", "dispatch:test")):
                for path in (self.fast, nested, alias):
                    write_toml(self.config, f'[fast_tmp]\npath = "{self.disk}"\nmax_age_hours = 0\n[disk_scratch]\npath = "{path}"\n')
                    self.assertEqual(clean_scratch.main(["--config", str(self.config), *args]), 1)
                    self.assertTrue(candidate.is_dir())
            write_toml(self.config, f'[fast_tmp]\npath = "{nested}"\n[disk_scratch]\npath = "{self.disk}"\n')
            self.assertEqual(clean_scratch.main(["--config", str(self.config), "--apply"]), 1)
            clean_scratch.clean_disk(clean_scratch_config.DiskScratch(self.disk, 0, None), clean_scratch.Report(False))
        self.assertFalse(candidate.exists())

    def test_ancestor_descent_and_owner_markers_cannot_approve_temp(self) -> None:
        candidate = self.fast / "aoci.owner"
        candidate.mkdir(mode=0o700)
        (candidate / clean_scratch.OWNER_MARKER).write_text("dispatch:test", encoding="utf-8")
        ancestor = clean_scratch_config.DiskScratch(self.root, 0, None)
        settings = clean_scratch_config.Settings(clean_scratch_config.FastTmp(self.fast, None, None, 0), ancestor)
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast):
            report = clean_scratch.Report(False)
            clean_scratch.clean_owner(settings, "dispatch:test", report)
            clean_scratch.clean_root(self.root, 0, None, report, clean_scratch.Layout(descend=("fast",)))
        self.assertTrue(candidate.is_dir())
        self.assertIn({"path": str(self.fast), "reason": "protected-temp-root"}, report.skipped)
