from __future__ import annotations

import os
import subprocess
import time
import unittest
from unittest import mock

from scripts import clean_scratch
from scripts.practice_builds.scratch_cleanup import config as clean_scratch_config
from scripts.practice_builds.scratch_cleanup import removal

if __package__:
    from .clean_scratch_fixture import (
        INSTALL,
        SCRIPT,
        WRAPPER,
        CleanScratchCase,
        age,
        write_toml,
    )
else:
    from clean_scratch_fixture import (
        INSTALL,
        SCRIPT,
        WRAPPER,
        CleanScratchCase,
        age,
        write_toml,
    )


class CleanScratchTests(CleanScratchCase):
    def test_apply_rechecks_process_use_after_initial_snapshot(self) -> None:
        stale = self.stale_dir(self.disk, "newly-busy")
        age(stale, 30 * 86400)
        report = clean_scratch.Report(dry_run=False)
        with mock.patch.object(removal, "process_paths_in_use", return_value={stale}):
            clean_scratch.clean_disk(clean_scratch_config.load_settings(self.config).disk_scratch, report)
        self.assertTrue(stale.is_dir())
        self.assertIn({"path": str(stale), "reason": "skipped-in-use"}, report.skipped)

    def test_dry_run_is_default_and_keeps_files(self) -> None:
        stale = self.stale_dir(self.fast, "old-run")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(stale.is_dir())
        self.assertIn("dry-run", proc.stdout)
        self.assertRegex(proc.stdout, r"\d+ bytes")
        self.assertRegex(proc.stdout, r"\d+ inodes")

    def test_apply_removes_stale_dirs_and_reports_reclaimed(self) -> None:
        stale = self.stale_dir(self.disk, "old-build", b"x" * 64)
        age(stale, 2 * 86400)
        fresh = self.disk / "fresh-build"
        fresh.mkdir()
        (fresh / "keep.bin").write_bytes(b"keep")
        age(fresh, -3600)
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.is_dir())
        self.assertIn("reclaimed", proc.stdout)
        self.assertNotIn("dry-run", proc.stdout)

    def test_size_pressure_keeps_newer_child_after_oldest_drop(self) -> None:
        older = self.stale_dir(self.disk, "older-build", b"x" * 4096)
        newer = self.stale_dir(self.disk, "newer-build", b"y" * 64)
        age(older, 3 * 86400)
        age(newer, -3600)
        write_toml(
            self.config,
            "\n".join(
                [
                    "[disk_scratch]",
                    f'path = "{self.disk.as_posix()}"',
                    "max_age_days = 30",
                    "max_size_gb = 0.000001",
                    "",
                ]
            ),
        )
        settings = clean_scratch_config.load_settings(self.config)
        report = clean_scratch.Report(dry_run=False)
        with mock.patch.object(time, "time", return_value=time.time() + 4 * 86400):
            clean_scratch.clean_disk(settings.disk_scratch, report)
        self.assertFalse(older.exists())
        self.assertTrue(newer.exists())

    def test_age_only_cleanup_does_not_read_recent_children(self) -> None:
        write_toml(self.config, f'[disk_scratch]\npath = "{self.disk.as_posix()}"\nmax_age_days = 14\n')
        for index in range(5):
            fresh = self.disk / f"fresh-{index}"
            (fresh / "deep/er").mkdir(parents=True)
        report = clean_scratch.Report(dry_run=True)
        with mock.patch("scripts.practice_builds.scratch_cleanup.mounts.os.scandir", wraps=os.scandir) as scandir:
            clean_scratch.clean_disk(clean_scratch_config.load_settings(self.config).disk_scratch, report)
        listed = [call.args[0] for call in scandir.call_args_list if str(call.args[0]) != str(self.disk)]
        self.assertEqual(listed, [], "only the root itself may be listed")
        self.assertEqual((report.removed, report.skipped), ([], []))

    def test_a_recent_entry_deep_in_an_old_child_keeps_it(self) -> None:
        write_toml(self.config, f'[disk_scratch]\npath = "{self.disk.as_posix()}"\nmax_age_days = 14\n')
        child = self.disk / "old-outside"
        (child / "a/b/c").mkdir(parents=True)
        later = time.time() + 15 * 86400
        os.utime(child / "a/b", (later, later))
        report = clean_scratch.Report(dry_run=False)
        with (
            mock.patch.object(time, "time", return_value=later),
            mock.patch("scripts.practice_builds.scratch_cleanup.mounts.os.scandir", wraps=os.scandir) as scandir,
        ):
            clean_scratch.clean_disk(clean_scratch_config.load_settings(self.config).disk_scratch, report)
        listed = [str(call.args[0]) for call in scandir.call_args_list if str(call.args[0]) != str(self.disk)]
        self.assertEqual(listed, [str(child), str(child / "a")])
        self.assertTrue((child / "a/b/c").is_dir())
        self.assertEqual((report.removed, report.skipped), ([], []))

    def test_age_only_cleanup_still_removes_old_children(self) -> None:
        write_toml(self.config, f'[disk_scratch]\npath = "{self.disk.as_posix()}"\nmax_age_days = 14\n')
        old = self.stale_dir(self.disk, "old", b"x" * 64)
        report = clean_scratch.Report(dry_run=False)
        later = time.time() + 15 * 86400
        fresh = self.disk / "fresh"
        fresh.mkdir()
        os.utime(fresh, (later, later))
        with mock.patch.object(time, "time", return_value=later):
            clean_scratch.clean_disk(clean_scratch_config.load_settings(self.config).disk_scratch, report)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.is_dir())
        self.assertGreaterEqual(report.reclaimed_bytes, 64)

    def test_source_has_no_machine_paths(self) -> None:
        text = SCRIPT.read_text(encoding="utf-8") + WRAPPER.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"/(?:mnt|home|media|srv|Users)/")

    @unittest.skipIf(os.name == "nt", "install.sh needs a POSIX shell")
    def test_install_dry_run_lists_clean_scratch_and_wait_for_cpu(self) -> None:
        home = self.root / "home"
        env = self.isolated_env(HOME=str(home), XDG_DATA_HOME=str(self.root / "data"))
        dry = subprocess.run(["/bin/sh", str(INSTALL), "--dry-run", "--host", "none"], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("clean-scratch", dry.stdout)
        self.assertIn("wait-for-cpu", dry.stdout)
        self.assertFalse((home / ".local/bin/clean-scratch").exists())
