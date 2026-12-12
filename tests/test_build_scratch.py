from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WITH_SCRATCH = ROOT / "scripts/with-build-scratch"
CLEAN_SCRATCH = ROOT / "scripts/clean-build-scratch"
FAKE_TEST = """#!/bin/sh
# macOS stat(/dev/fd/N) does not name the open directory, so test -ef mismatches.
[ "$1" = /dev/fd/9 ] && exit 1
exec /usr/bin/test "$@"
"""


class BuildScratchTests(unittest.TestCase):
    def test_cleanup_removes_run_when_dev_fd_identity_lies(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            bindir, scratch = root / "bin", root / "scratch"
            bindir.mkdir()
            scratch.mkdir()
            fake = bindir / "test"
            fake.write_text(FAKE_TEST, encoding="utf-8")
            fake.chmod(0o755)
            env = os.environ | {"BUILD_SCRATCH_ROOT": str(scratch), "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}
            started = subprocess.run([str(WITH_SCRATCH), "printenv", "TMPDIR"], capture_output=True, text=True, env=env, check=False)
            self.assertEqual(started.returncode, 0, started.stderr)
            run_dir = Path(started.stdout.strip())
            self.assertTrue(run_dir.is_dir(), started.stdout)
            cleaned = subprocess.run([str(CLEAN_SCRATCH), "agent-practice-builds"], capture_output=True, text=True, env=env, check=False)
            self.assertEqual((cleaned.returncode, cleaned.stderr), (0, ""))
            self.assertFalse(run_dir.exists(), "cleanup left the idle run directory in place")
