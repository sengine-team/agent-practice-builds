from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path

if __package__:
    from .clean_scratch_fixture import SCRIPT, CleanScratchCase, age
else:
    from clean_scratch_fixture import SCRIPT, CleanScratchCase, age


class CleanScratchLayoutTests(CleanScratchCase):
    """Shared roots, excluded children, watermark key names, root isolation and single tree walks."""

    @unittest.skipUnless(os.name == "posix", "needs POSIX directory permissions")
    def test_apply_skips_tree_with_non_writable_child_and_continues(self) -> None:
        blocked = self.stale_dir(self.fast, "blocked-run")
        child = self.stale_dir(blocked, "child")
        age(blocked, 4 * 3600)
        later = self.stale_dir(self.fast, "later-run", b"abcd")
        child.chmod(0o500)
        self.addCleanup(child.chmod, 0o700)
        if os.access(child, os.W_OK):
            self.skipTest("test user can write to a read-only directory")

        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIn({"path": str(blocked), "reason": "permission-denied"}, report["skipped"])
        self.assertEqual(report["removed"], [str(later)])
        self.assertEqual(report["reclaimed_bytes"], 4)
        self.assertEqual(report["reclaimed_inodes"], 2)
        self.assertTrue((blocked / "data.bin").is_file())
        self.assertTrue((child / "data.bin").is_file())
        self.assertEqual(child.stat().st_mode & 0o777, 0o500)
        self.assertFalse(later.exists())

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/self/fd").is_dir(), "needs Linux procfs")
    def test_apply_skips_open_file_and_cwd_without_markers(self) -> None:
        live = self.stale_dir(self.fast, "live")
        deep = self.stale_dir(live, "nested")
        age(live, 3 * 3600)
        neighbor = self.stale_dir(self.fast, "live-neighbor")
        cwd_run = self.stale_dir(self.disk, "working-dir")
        cwd = self.stale_dir(cwd_run, "nested")
        age(cwd_run, 2 * 86400)
        with (deep / "data.bin").open("rb"), subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"],
            cwd=cwd,
            stdin=subprocess.PIPE,
        ) as worker:
            try:
                proc = self.run_cli("--apply", "--json")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                skipped = json.loads(proc.stdout)["skipped"]
                for path in (live, cwd_run):
                    self.assertIn({"path": str(path), "reason": "skipped-in-use"}, skipped)
                    self.assertTrue(path.is_dir())
                self.assertFalse(neighbor.exists())
            finally:
                worker.communicate(timeout=5)

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "needs Unix sockets")
    def test_live_socket_or_lock_in_root_skips_only_itself(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        sock.bind(str(self.fast / "live.sock"))
        sock.listen(1)
        (self.fast / "run.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(self.fast / "run.pid", 3 * 3600)
        stale = self.stale_dir(self.fast, "old-run")
        self.fast_only("max_age_hours = 1")
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        self.assertTrue((self.fast / "live.sock").exists())
        self.assertTrue((self.fast / "run.pid").exists())
        reasons = {item["path"]: item["reason"] for item in json.loads(proc.stdout)["skipped"]}
        self.assertNotIn(str(self.fast), reasons)
        self.assertEqual(reasons[str(self.fast / "run.pid")], "active-pid")

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "needs Unix sockets")
    def test_live_socket_at_any_depth_keeps_its_tree_and_empty_socket_dir_goes(self) -> None:
        tmux = self.stale_dir(self.fast, "tmux-1000")
        nested = self.stale_dir(self.stale_dir(self.fast, "app-run"), "sockets")
        empty = self.fast / "tmux-1001"
        empty.mkdir()
        for directory in (tmux, nested):
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(server.close)
            server.bind(str(directory / "default"))
            server.listen(1)
        for path in (tmux, nested.parent, empty):
            age(path, 3 * 3600)
        self.fast_only("max_age_hours = 1")
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        reasons = {item["path"]: item["reason"] for item in json.loads(proc.stdout)["skipped"]}
        self.assertEqual(reasons[str(tmux)], "active-socket")
        self.assertEqual(reasons[str(nested.parent)], "active-socket")
        self.assertTrue((tmux / "default").exists())
        self.assertTrue((nested / "default").exists())
        self.assertFalse(empty.exists())

    def test_shared_roots_age_each_child_and_agent_ops_is_excluded(self) -> None:
        user = os.environ.get("USER", "me")
        roots = [self.fast / f"pytest-of-{user}", self.fast / "aoci", self.fast / "extra-ci"]
        kept: list[Path] = []
        gone: list[Path] = []
        for shared in roots:
            shared.mkdir()
            gone.append(self.stale_dir(shared, "old"))
            fresh = shared / "fresh"
            fresh.mkdir()
            (fresh / "now.txt").write_text("now", encoding="utf-8")
            kept.append(fresh)
        (roots[0] / "pytest-current").symlink_to(kept[0])
        owned = self.fast / "agent-ops"
        owned.mkdir()
        kept.append(self.stale_dir(owned, "pane-state"))
        age(owned, 3 * 3600)
        self.fast_only("max_age_hours = 1", 'descend = ["extra-ci"]')
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for path in gone:
            self.assertFalse(path.exists(), path)
        for path in [*kept, *roots, roots[0] / "pytest-current"]:
            self.assertTrue(path.exists() or path.is_symlink(), path)
        skipped = json.loads(proc.stdout)["skipped"]
        self.assertIn({"path": str(owned), "reason": "excluded"}, skipped)

    def test_only_explicit_watermark_keys_evict_idle_children(self) -> None:
        idle = self.stale_dir(self.fast, "idle-two-hours")
        age(idle, 2 * 3600)
        busy = self.fast / "busy-now"
        busy.mkdir()
        (busy / "out.log").write_text("x", encoding="utf-8")
        self.fast_only("max_age_hours = 24", "warn_bytes_pct = 0", "warn_inodes_pct = 0", "spill_to_disk = true")
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(idle.exists())
        self.fast_only("max_age_hours = 24", "byte_watermark_pct = 0")
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(idle.exists())
        self.assertTrue(busy.exists())
        self.fast_only("inode_watermark_pct = 101")
        self.assertEqual(self.run_cli().returncode, 1)
        self.fast_only('descend = "aoci"')
        self.assertEqual(self.run_cli().returncode, 1)

    def test_reports_stay_inside_test_roots_despite_host_env(self) -> None:
        self.stale_dir(self.fast, "old-run")
        self.fast_only("max_age_hours = 1")
        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        reported = [*payload["removed"], *(item["path"] for item in payload["skipped"])]
        self.assertTrue(reported)
        for path in reported:
            self.assertTrue(Path(path).is_relative_to(self.root), path)

    def test_each_tree_is_walked_once(self) -> None:
        stale = self.stale_dir(self.fast, "old-run")
        deep = stale / "a" / "b"
        deep.mkdir(parents=True)
        (deep / "leaf.bin").write_bytes(b"leaf")
        age(stale, 3 * 3600)
        self.fast_only("max_age_hours = 1")
        counter = (
            "import collections, json, os, runpy, sys\n"
            "calls = collections.Counter()\n"
            "real = os.scandir\n"
            "def counted(path='.'):\n"
            "    calls[os.fspath(path)] += 1\n"
            "    return real(path)\n"
            "os.scandir = counted\n"
            "sys.argv = [sys.argv[1], '--config', sys.argv[2], '--dry-run']\n"
            "try:\n"
            "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
            "except SystemExit:\n"
            "    pass\n"
            "print(json.dumps(calls), file=sys.stderr)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-c", counter, str(SCRIPT), str(self.config)],
            capture_output=True,
            text=True,
            env=self.cli_env(),
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        calls: dict[str, int] = json.loads(proc.stderr.strip().splitlines()[-1])
        self.assertEqual(calls.get(str(stale / "a")), 1, calls)
        self.assertEqual(calls.get(str(deep)), 1, calls)
