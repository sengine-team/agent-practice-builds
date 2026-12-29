from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import final, override

from scripts.practice_builds.sidecar_init import scratch_scripts


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in {"AGENT_PRACTICE_SIDECAR", "GIT_DIR", "GIT_COMMON_DIR", "BUILD_SCRATCH_ROOT"}}


OWNER_VARS = ("AGENT_OPS_DISPATCH_ID", "HERDR_PANE_ID", "CLAUDE_SESSION_ID")


@final
class BuildScratchOwnerMarkerTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.addCleanup((temp := tempfile.TemporaryDirectory()).cleanup)
        self.tmp = Path(temp.name).resolve()
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.wrapper = self.tmp / "with-build-scratch"
        self.wrapper.write_text(scratch_scripts.WITH_BUILD_SCRATCH_TEMPLATE.format(project="demo"), encoding="utf-8")
        self.wrapper.chmod(0o755)

    def _marker(self, **owner_env: str) -> tuple[subprocess.CompletedProcess[str], str | None]:
        env = {k: v for k, v in _clean_env().items() if k not in OWNER_VARS}
        env.update(owner_env, BUILD_SCRATCH_ROOT=str(self.scratch))
        script = 'cat "$TMPDIR/.build-scratch-owner" 2>/dev/null || echo NONE; echo ran'
        proc = subprocess.run([str(self.wrapper), "sh", "-c", script], env=env, capture_output=True, text=True, check=False)
        lines = proc.stdout.splitlines()
        return proc, None if not lines or lines[0] == "NONE" else lines[0]

    def test_owner_marker_priority_order(self) -> None:
        cases: list[tuple[dict[str, str], str | None]] = [
            ({"AGENT_OPS_DISPATCH_ID": "d-1", "HERDR_PANE_ID": "w1:p2", "CLAUDE_SESSION_ID": "s-3"}, "dispatch:d-1"),
            ({"HERDR_PANE_ID": "w1:p2", "CLAUDE_SESSION_ID": "s-3"}, "pane:w1:p2"),
            ({"CLAUDE_SESSION_ID": "s-3"}, "session:s-3"),
            ({}, None),
        ]
        for owner_env, expected in cases:
            with self.subTest(owner_env=owner_env):
                proc, marker = self._marker(**owner_env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(marker, expected)
                self.assertIn("ran", proc.stdout)

    def test_invalid_owner_id_is_not_written_and_build_runs(self) -> None:
        for bad in ("bad id", "x/y", "a" * 129):
            with self.subTest(bad=bad[:10]):
                proc, marker = self._marker(HERDR_PANE_ID=bad)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIsNone(marker)
                self.assertIn("ran", proc.stdout)
                self.assertIn("invalid owner id", proc.stderr)
        proc, marker = self._marker(HERDR_PANE_ID="a" * 128)
        self.assertEqual(marker, "pane:" + "a" * 128, proc.stderr)


if __name__ == "__main__":
    unittest.main()
