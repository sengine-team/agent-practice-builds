from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from typing import TYPE_CHECKING

from scripts.practice_builds.scratch_cleanup import activity
from scripts.practice_builds.scratch_cleanup import procfs as clean_scratch_procfs

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .clean_scratch_fixture import CleanScratchCase, age
else:
    from clean_scratch_fixture import CleanScratchCase, age


class CleanScratchProcfsTests(CleanScratchCase):
    def test_mapped_names_protect_literal_and_escaped_newlines(self) -> None:
        name = self.disk / r"a\012b\012c"
        (self.fast / "maps").write_text(f"1-2 r--p 0 00:00 1 {name} (deleted)\n", encoding="utf-8")
        paths = set(clean_scratch_procfs.mapped_paths(self.fast))
        for candidate in (name, self.disk / "a\nb\nc", self.disk / "a\\012b\nc"):
            self.assertTrue(clean_scratch_procfs.path_in_use(candidate, paths))

    def test_process_root_is_protected_even_when_own_handles_are_skipped(self) -> None:
        process = self.fast / "123"
        process.mkdir()
        root = self.disk / "rootfs"
        root.mkdir()
        (process / "root").symlink_to(root)
        (process / "cwd").symlink_to(self.fast)
        (process / "environ").write_bytes(b"")
        links, _, _ = clean_scratch_procfs.process_handles(process, handles=False, include_cmdline=False)
        paths = clean_scratch_procfs.link_targets(links)
        self.assertIn(root, paths)

    def test_manifest_lockfiles_do_not_trigger_active_pid_skip(self) -> None:
        uv_dir = self.stale_dir(self.fast, "uv-repo")
        (uv_dir / "uv.lock").write_text("version = 1\nrevision = 3\n", encoding="utf-8")
        age(uv_dir, 3 * 3600)
        cargo_dir = self.stale_dir(self.fast, "cargo-repo")
        (cargo_dir / "Cargo.lock").write_text(f"# generated\nversion = {os.getpid()}\n", encoding="utf-8")
        age(cargo_dir, 3 * 3600)
        named_lock_dir = self.stale_dir(self.fast, "named-lock")
        (named_lock_dir / "worker.lock").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(named_lock_dir, 3 * 3600)
        non_pid_lock_dir = self.stale_dir(self.fast, "non-pid-lock")
        (non_pid_lock_dir / "lock").write_text(f"version = {os.getpid()}\n", encoding="utf-8")
        age(non_pid_lock_dir, 3 * 3600)
        top_uv = self.fast / "uv.lock"
        top_uv.write_text("version = 1\n", encoding="utf-8")
        age(top_uv, 3 * 3600)
        live_pid_dir = self.stale_dir(self.fast, "live-pidfile")
        (live_pid_dir / "worker.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(live_pid_dir, 3 * 3600)
        flocked_dir: Path | None = None
        if os.name == "posix":
            import fcntl

            flocked_dir = self.stale_dir(self.fast, "flocked-file")
            lock_file = flocked_dir / "worker.lock"
            lock_file.write_text("", encoding="utf-8")
            age(flocked_dir, 3 * 3600)
            fd = os.open(lock_file, os.O_RDONLY)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        reasons = {item["path"]: item["reason"] for item in payload["skipped"]}
        for gone in (uv_dir, cargo_dir, named_lock_dir, non_pid_lock_dir, top_uv):
            self.assertFalse(gone.exists(), f"expected {gone.name} removed, skipped={reasons.get(str(gone))}")
        self.assertTrue(live_pid_dir.is_dir())
        self.assertEqual(reasons[str(live_pid_dir)], "active-pid")
        if flocked_dir is not None:
            self.assertTrue(flocked_dir.is_dir())
            self.assertIn(reasons[str(flocked_dir)], {"active-lock", "skipped-in-use"})
            self.assertEqual(activity.active_reason(flocked_dir), "active-lock")

    @unittest.skipUnless(sys.platform == "linux", "needs Linux /proc")
    def test_live_argv_path_blocks(self) -> None:
        tree = self.stale_dir(self.fast, "aoci.argv")
        holder = subprocess.Popen(
            [sys.executable, "-I", "-c", "print('ready', flush=True); import time; time.sleep(60)", str(tree)],
            stdout=subprocess.PIPE,
            text=True,
        )
        assert holder.stdout is not None
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "ready")
        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertNotIn(str(tree), payload["removed"])
        self.assertIn({"path": str(tree), "reason": "skipped-in-use"}, payload["skipped"])


if __name__ == "__main__":
    unittest.main()
