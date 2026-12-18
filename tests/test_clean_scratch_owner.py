from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import unittest
from typing import TYPE_CHECKING

from scripts import clean_scratch

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .clean_scratch_fixture import CleanScratchCase, age
else:
    from clean_scratch_fixture import CleanScratchCase, age

OWNER = "dispatch:d-1"
HOLD_FD = "import sys,time; f=open(sys.argv[1]); print('ready', flush=True); time.sleep(60)"
HOLD_LOCKED = "import time; print('ready', flush=True); time.sleep(60)"
HOLD_NONDUMPABLE = (
    "import ctypes,time; ctypes.CDLL(None).prctl(4, 0, 0, 0, 0); print('ready', flush=True); time.sleep(60)"
)
HOLD_MAP = (
    "import mmap,os,sys,time; f=open(sys.argv[1],'r+b'); m=mmap.mmap(f.fileno(),0); f.close(); os.closerange(3, 1024);"
    " print('ready', flush=True); time.sleep(60)"
)


@unittest.skipUnless(sys.platform == "linux", "owner cleanup reads /proc")
class CleanScratchOwnerTests(CleanScratchCase):
    def run_dir(self, name: str, owner: str | None = OWNER) -> Path:
        path = self.disk / name
        path.mkdir()
        (path / ".build-scratch-project").write_text("demo\n", encoding="utf-8")
        (path / "data.bin").write_bytes(b"x" * 32)
        if owner is not None:
            (path / ".build-scratch-owner").write_text(f"{owner}\n", encoding="utf-8")
        return path

    def owner_json(self, *args: str, owner: str = OWNER) -> dict[str, object]:
        proc = self.run_cli("--owner", owner, "--json", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload: dict[str, object] = json.loads(proc.stdout)
        return payload

    def hold(self, *cmd: str, cwd: Path | None = None, tmpdir: Path | None = None) -> None:
        env = self.isolated_env(**({"TMPDIR": str(tmpdir)} if tmpdir is not None else {}))
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, text=True)
        assert proc.stdout is not None
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        if sys.executable in cmd:
            self.assertEqual(proc.stdout.readline().strip(), "ready")

    def test_removes_fresh_matching_run_and_defaults_to_dry_run(self) -> None:
        run = self.run_dir("demo.fresh")
        dry = self.owner_json()
        self.assertTrue(run.is_dir())
        self.assertEqual(dry["removed"], [str(run)])
        applied = self.owner_json("--apply")
        self.assertFalse(run.exists())
        self.assertEqual(applied["removed"], [str(run)])
        self.assertEqual(applied["skipped"], [])

    def test_keeps_other_owners_and_unmarked_runs_even_when_old(self) -> None:
        other = self.run_dir("demo.other", "dispatch:d-2")
        bare = self.run_dir("demo.bare", "d-1")
        unmarked = self.run_dir("demo.unmarked", None)
        linked = self.run_dir("demo.linked", None)
        target = self.root / "owner-target"
        target.write_text(f"{OWNER}\n", encoding="utf-8")
        (linked / ".build-scratch-owner").symlink_to("../../owner-target")
        for path in (other, bare, unmarked, linked):
            age(path, 30 * 86400)
        payload = self.owner_json("--apply")
        self.assertEqual(payload["removed"], [])
        self.assertEqual(payload["skipped"], [])
        for path in (other, bare, unmarked, linked):
            self.assertTrue(path.is_dir(), path)

    def assert_kept(self, run: Path, reason: str) -> None:
        payload = self.owner_json("--apply")
        self.assertTrue(run.is_dir())
        self.assertEqual(payload["removed"], [])
        self.assertEqual(payload["skipped"], [{"path": str(run), "reason": reason}])

    def test_keeps_run_while_flock_is_held(self) -> None:
        run = self.run_dir("demo.locked")
        self.hold("flock", "--exclusive", str(run), sys.executable, "-c", HOLD_LOCKED)
        self.assert_kept(run, "active-lock")

    def test_keeps_run_with_open_fd(self) -> None:
        run = self.run_dir("demo.fd")
        self.hold(sys.executable, "-c", HOLD_FD, str(run / "data.bin"))
        self.assert_kept(run, "skipped-in-use")

    def test_keeps_run_used_as_cwd(self) -> None:
        run = self.run_dir("demo.cwd")
        self.hold("sleep", "60", cwd=run)
        self.assert_kept(run, "skipped-in-use")

    def test_keeps_run_with_mapped_file(self) -> None:
        run = self.run_dir("demo.map")
        self.hold(sys.executable, "-c", HOLD_MAP, str(run / "data.bin"))
        self.assert_kept(run, "skipped-in-use")

    def test_keeps_run_named_by_live_tmpdir(self) -> None:
        run = self.run_dir("demo.tmpdir")
        self.hold("sleep", "60", tmpdir=run)
        self.assert_kept(run, "skipped-in-use")

    def test_keeps_run_with_live_socket_or_pid_file(self) -> None:
        sock_run = self.run_dir("demo.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(sock_run / "agent.sock"))
        server.listen(1)
        self.assert_kept(sock_run, "active-socket")
        server.close()
        (sock_run / "agent.sock").unlink()
        pid_run = sock_run
        (pid_run / "build.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.assert_kept(pid_run, "active-pid")

    def test_keeps_run_with_live_socket_below_top_level(self) -> None:
        run = self.run_dir("demo.nested")
        (run / "srv").mkdir()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(run / "srv" / "agent.sock"))
        server.listen(1)
        self.assert_kept(run, "active-socket")

    def test_own_lock_fd_does_not_block_removal(self) -> None:
        run = self.run_dir("demo.own")
        report = clean_scratch.Report(dry_run=False)
        clean_scratch.clean_owner(clean_scratch.load_settings(self.config), OWNER, report)
        self.assertFalse(run.exists())
        self.assertEqual(report.removed, [str(run)])

    def test_age_pass_keeps_run_named_by_live_tmpdir(self) -> None:
        run = self.run_dir("demo.age")
        age(run, 30 * 86400)
        self.hold("sleep", "60", tmpdir=run)
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(run.is_dir())
        self.assertIn({"path": str(run), "reason": "skipped-in-use"}, json.loads(proc.stdout)["skipped"])

    def test_malformed_owner_exits_2(self) -> None:
        run = self.run_dir("demo.bad")
        for bad in ("d-1", "dispatch:", "dispatch:a b", "other:x", "dispatch:" + "a" * 129):
            proc = self.run_cli("--owner", bad, "--apply")
            self.assertEqual(proc.returncode, 2, bad)
        self.assertTrue(run.is_dir())


    def test_reports_unreadable_same_user_process_and_still_cleans(self) -> None:
        run = self.run_dir("demo.blocked")
        self.hold(sys.executable, "-c", HOLD_NONDUMPABLE)
        payload = self.owner_json("--apply")
        self.assertFalse(run.exists())
        unreadable = payload["unreadable_processes"]
        assert isinstance(unreadable, list)
        self.assertTrue(unreadable)
        text = self.run_cli("--owner", OWNER)
        self.assertIn("note: ignored unreadable fds, maps or environ of same-user processes:", text.stdout)


if __name__ == "__main__":
    unittest.main()
