from __future__ import annotations

import os
import socket
import subprocess
import sys
import unittest
from unittest import mock

from scripts.practice_builds.scratch_cleanup import locks as clean_scratch_locks

if __package__:
    from .clean_scratch_fixture import CleanScratchCase, age, write_toml
else:
    from clean_scratch_fixture import CleanScratchCase, age, write_toml


class CleanScratchLockTests(CleanScratchCase):
    def test_active_pid_lock_is_refused(self) -> None:
        live = self.stale_dir(self.fast, "live-run")
        (live / "lock").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(live, 3 * 3600)
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(live.is_dir())
        self.assertIn("active", proc.stdout.lower() + proc.stderr.lower())
        if os.name == "posix":
            import fcntl

            locked = self.stale_dir(self.fast, "flock-run")
            fd = os.open(locked, os.O_RDONLY)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            proc = self.run_cli("--apply")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(locked.is_dir())
            held_root = self.root / "held-root"
            held_root.mkdir()
            nested = self.stale_dir(held_root, "inside-run")
            write_toml(self.config, f'[fast_tmp]\npath = "{held_root.as_posix()}"\nmax_age_hours = 0\n')
            root_fd = os.open(held_root, os.O_RDONLY)
            self.addCleanup(os.close, root_fd)
            fcntl.flock(root_fd, fcntl.LOCK_EX)
            proc = self.run_cli("--apply")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(nested.is_dir())

    def test_stale_lock_and_socket_from_dead_process_are_removed(self) -> None:
        dead = subprocess.Popen([sys.executable, "-c", "raise SystemExit(0)"])
        dead.wait()
        stale = self.stale_dir(self.fast, "dead-run")
        (stale / "lock").write_text(f"{dead.pid}\n", encoding="utf-8")
        sock_path = stale / "sock"
        if hasattr(socket, "AF_UNIX"):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(str(sock_path))
            sock.close()
        age(stale, 3 * 3600)
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())


class WindowsPidProbeTests(unittest.TestCase):
    def test_out_of_range_pid_is_not_alive_on_windows(self) -> None:
        with (
            mock.patch.object(clean_scratch_locks.os, "name", "nt"),
            mock.patch.object(clean_scratch_locks, "_windows_pid_alive", side_effect=AssertionError) as probe,
        ):
            self.assertFalse(clean_scratch_locks.pid_alive(99999999999))
            self.assertFalse(clean_scratch_locks.pid_alive(clean_scratch_locks.MAX_WINDOWS_PID + 1))
        probe.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows process probe")
    def test_windows_probe_accepts_full_dword_range(self) -> None:
        self.assertFalse(clean_scratch_locks.pid_alive(2**31 + 7))
        self.assertFalse(clean_scratch_locks.pid_alive(clean_scratch_locks.MAX_WINDOWS_PID))


if __name__ == "__main__":
    unittest.main()
