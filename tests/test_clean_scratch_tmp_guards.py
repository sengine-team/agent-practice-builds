from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import unittest
from typing import TYPE_CHECKING
from unittest import mock

from scripts import clean_scratch, clean_scratch_tmp

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .clean_scratch_fixture import CleanScratchCase
else:
    from clean_scratch_fixture import CleanScratchCase


@unittest.skipUnless(sys.platform == "linux", "requires Linux process and mount evidence")
class NamedTempGuardTests(CleanScratchCase):
    def named_tree(self, name: str = "aoci.test") -> Path:
        path = self.fast / name
        path.mkdir(mode=0o700)
        (path / "test_payload").touch()
        self.enterContext(mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast))
        self.enterContext(mock.patch.object(clean_scratch_tmp, "approved_uid", return_value=path.stat().st_uid))
        return path

    def run_named(self, *, dry_run: bool = True, pressure: bool = False) -> clean_scratch.Report:
        report = clean_scratch.Report(dry_run)
        layout = clean_scratch.Layout(descend=("suite*",), allow=("[a-z]*",))
        clean_scratch.clean_root(self.fast, 86400 if pressure else 0, (lambda _: True) if pressure else None, report, layout)
        return report

    def test_named_mounts_rejected_before_age_and_under_lock(self) -> None:
        if subprocess.run(["unshare", "-Urm", "true"], capture_output=True, check=False).returncode:
            self.skipTest("no unprivileged mount namespace")
        bind = self.named_tree()
        ram = self.fast / "aobase.ram"
        ram.mkdir(mode=0o700)
        for path in (bind, ram):
            (path / "test_mount").mkdir()
        source = self.root / "bind source"
        source.mkdir()
        marker = source / "keep"
        marker.write_text("intact", encoding="utf-8")
        script = """
set -eu
mount --bind "$1" "$2/aoci.test/test_mount"
mount -t tmpfs tmpfs "$2/aobase.ram/test_mount"
exec "$3" -B - "$2" <<'PY'
import os, sys
from pathlib import Path
from scripts import clean_scratch as clean, clean_scratch_tmp as policy
from scripts import clean_scratch_locks as locks, clean_scratch_mounts as mounts
root = Path(sys.argv[1])
policy.TMP_ROOT = root
policy.approved_uid = os.getuid
for dry in (True, False):
    report = clean.Report(dry)
    clean.clean_root(root, 0, None, report, clean.Layout(allow=("aoci.*", "aobase.*")))
    for candidate in root.iterdir():
        if {"path": str(candidate), "reason": "cross-device"} not in report.skipped:
            raise AssertionError(report)
        held = locks.try_exclusive_lock(candidate)
        if held is None:
            raise AssertionError("candidate lock unavailable")
        try:
            reason, _ = clean.refresh_temp(candidate, mounts.Tree(0, 0, 0), held)
            if reason != "cross-device":
                raise AssertionError(reason)
        finally:
            locks.release_lock(held)
PY
"""
        result = subprocess.run(
            ["unshare", "-Urm", "sh", "-c", script, "mount-test", source, self.fast, sys.executable],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "intact")
        self.assertTrue(bind.is_dir() and ram.is_dir())

    def test_provenance_binds_directory_and_is_refreshed(self) -> None:
        path = self.named_tree()
        info = path.stat()
        record = clean_scratch_tmp.HostEvidence(socket.gethostname(),path,info.st_dev,info.st_ino,info.st_uid,info.st_ctime_ns)
        self.assertEqual(clean_scratch_tmp.provenance_reason(path), "missing-host-provenance")
        with (mock.patch.object(clean_scratch_tmp,"trusted_evidence",side_effect=[record,None]),
              mock.patch.object(clean_scratch,"process_paths_in_use",return_value=set()),
              mock.patch.object(time,"time",return_value=time.time()+3700)):
            self.assertIn({"path":str(path),"reason":"missing-host-provenance"},self.run_named().skipped)
        path.rename(self.fast/"moved")
        path.mkdir(mode=0o700)
        with mock.patch.object(clean_scratch_tmp,"trusted_evidence",return_value=record):
            self.assertEqual(clean_scratch_tmp.provenance_reason(path),"changed-host-provenance")

    def test_age_and_pressure_use_exact_ctime_boundary(self) -> None:
        path = self.named_tree("aobase.clock")
        payload = path / "test_payload"
        self.enterContext(mock.patch.object(clean_scratch_tmp, "provenance_reason", return_value=None))
        self.enterContext(mock.patch.object(clean_scratch, "process_paths_in_use", return_value=set()))
        for mtime in (time.time() - 7200, time.time() + 7200):
            os.utime(payload, (mtime, mtime))
            newest_ctime = max(path.stat().st_ctime, payload.stat().st_ctime)
            for pressure in (False, True):
                with mock.patch.object(time, "time", return_value=newest_ctime + 3599.99):
                    skipped = self.run_named(pressure=pressure)
                    self.assertIn({"path": str(path), "reason": "temp-ctime-too-recent"}, skipped.skipped)
                with mock.patch.object(time, "time", return_value=newest_ctime + 3600):
                    self.assertEqual(self.run_named(pressure=pressure).removed, [str(path)])
        with mock.patch.object(time, "time", return_value=newest_ctime + 3601):
            self.assertEqual(self.run_named(dry_run=False).removed, [str(path)])
        self.assertFalse(path.exists())

    def test_missing_and_foreign_provenance_and_mount_evidence_keep_tree(self) -> None:
        path = self.named_tree()
        with mock.patch.object(time, "time", return_value=time.time() + 3700):
            for dry in (True, False):
                report = self.run_named(dry_run=dry)
                self.assertIn({"path": str(path), "reason": "missing-host-provenance"}, report.skipped)
                with mock.patch.object(clean_scratch_tmp, "provenance_reason", return_value="foreign-host-provenance"):
                    report = self.run_named(dry_run=dry)
                    self.assertIn({"path": str(path), "reason": "foreign-host-provenance"}, report.skipped)
                with mock.patch.object(clean_scratch, "temp_mounts", side_effect=[frozenset(), None]):
                    report = self.run_named(dry_run=dry)
                    self.assertIn({"path": str(path), "reason": "unreadable-mounts"}, report.skipped)
                self.assertTrue(path.is_dir())

    def test_allow_list_cannot_expand_globs_or_enable_descent(self) -> None:
        path = self.named_tree()
        other = self.fast / "another"
        other.mkdir()
        suite = self.fast / "suite1"
        suite.mkdir()
        nested = suite / "aobase.nested"
        nested.mkdir(mode=0o700)
        with mock.patch.object(time, "time", return_value=time.time() + 3700):
            report = self.run_named(dry_run=False)
        self.assertIn({"path": str(other), "reason": "not-allowed"}, report.skipped)
        self.assertIn({"path": str(suite), "reason": "not-allowed"}, report.skipped)
        self.assertIn({"path": str(path), "reason": "missing-host-provenance"}, report.skipped)
        self.assertTrue(nested.is_dir())

    def test_bound_datagram_socket_keeps_tree(self) -> None:
        path = self.named_tree()
        directory = path / "test_socket_dir"
        directory.mkdir()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
            listener.bind(str(directory / "s"))
            with (
                mock.patch.object(time, "time", return_value=time.time() + 3700),
                mock.patch.object(clean_scratch_tmp, "provenance_reason", return_value=None),
                mock.patch.object(clean_scratch, "tree_socket_live", return_value=False),
            ):
                report = self.run_named(dry_run=False)
        self.assertIn({"path": str(path), "reason": "unverified-temp-socket"}, report.skipped)
        self.assertTrue(path.is_dir())

    def test_live_process_references_keep_named_tree(self) -> None:
        path = self.named_tree()
        payload = path / "test_payload"
        payload.write_bytes(b"payload")
        actions = {
            "fd": "handle = open(os.environ.pop('HOLD_PATH'), 'rb')",
            "cwd": "os.chdir(os.environ.pop('HOLD_PATH'))",
            "map": "with open(os.environ.pop('HOLD_PATH'), 'rb') as f: mapped = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)",
            "tmpdir": "pass",
            "argv": "pass",
            "relative-argv": "pass",
            "relative-tmpdir": "pass",
        }
        for kind, action in actions.items():
            env = self.isolated_env()
            if kind in {"fd", "map", "cwd"}:
                # Pass the path over stdin so argv and the original environment
                # do not independently make the fixture look live.
                action = action.replace("os.environ.pop('HOLD_PATH')", "sys.stdin.readline().strip()")
            elif kind in {"tmpdir", "relative-tmpdir"}:
                env["TMPDIR"] = path.name if kind.startswith("relative") else str(path)
            program = "import mmap, os, sys\n" + action + "\nprint('ready', flush=True)\nsys.stdin.read()"
            args = [sys.executable, "-c", program]
            if kind in {"argv", "relative-argv"}:
                args.append(str(payload.relative_to(self.fast) if kind.startswith("relative") else payload))
            with (
                self.subTest(kind=kind),
                subprocess.Popen(args, cwd=self.fast, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process,
            ):
                assert process.stdin is not None
                assert process.stdout is not None
                process.stdin.write(str(path if kind == "cwd" else payload) + "\n")
                process.stdin.flush()
                try:
                    self.assertEqual(process.stdout.readline().strip(), "ready")
                    with (
                        mock.patch.object(time, "time", return_value=time.time() + 3700),
                        mock.patch.object(clean_scratch_tmp, "provenance_reason", return_value=None),
                    ):
                        report = self.run_named(dry_run=False)
                    self.assertIn({"path": str(path), "reason": "skipped-in-use"}, report.skipped)
                    self.assertTrue(path.is_dir())
                finally:
                    process.stdin.close()

    def test_unreadable_process_evidence_keeps_tree(self) -> None:
        path = self.named_tree()

        def unreadable(*, skip_own_handles: bool, unreadable: list[str], strict: bool) -> set[Path]:
            self.assertTrue(skip_own_handles and strict)
            unreadable.append("123")
            return set()

        with (
            mock.patch.object(time, "time", return_value=time.time() + 3700),
            mock.patch.object(clean_scratch_tmp, "provenance_reason", return_value=None),
            mock.patch.object(clean_scratch, "process_paths_in_use", side_effect=unreadable),
        ):
            report = self.run_named(dry_run=False)
        self.assertIn({"path": str(path), "reason": "unreadable-processes"}, report.skipped)
        self.assertTrue(path.is_dir())
