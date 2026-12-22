from __future__ import annotations

import json
import subprocess
import sys

if __package__:
    from .clean_scratch_fixture import SCRIPT, CleanScratchCase
else:
    from clean_scratch_fixture import SCRIPT, CleanScratchCase


class CleanScratchCliTests(CleanScratchCase):
    def test_help_and_unknown_flag(self) -> None:
        help_proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--help"], capture_output=True, text=True, env=self.cli_env(), check=False
        )
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("Usage: clean-scratch", help_proc.stdout + help_proc.stderr)
        for flag in ("--dry-run", "--apply", "--json", "--config"):
            self.assertIn(flag, help_proc.stdout)
        bad = self.run_cli("--nope")
        self.assertEqual(bad.returncode, 2)

    def test_json_output_reports_bytes_and_inodes(self) -> None:
        self.stale_dir(self.fast, "json-run", b"abcd")
        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["dry_run"])
        self.assertGreater(payload["reclaimed_bytes"], 0)
        self.assertGreater(payload["reclaimed_inodes"], 0)
        apply_proc = self.run_cli("--apply", "--json")
        applied = json.loads(apply_proc.stdout)
        self.assertFalse(applied["dry_run"])
        self.assertGreater(applied["reclaimed_bytes"], 0)

    def test_malformed_owner_exits_2(self) -> None:
        run = self.stale_dir(self.fast, "demo.bad")
        for bad in ("d-1", "dispatch:", "dispatch:a b", "other:x", "dispatch:" + "a" * 129):
            proc = self.run_cli("--owner", bad, "--apply")
            self.assertEqual(proc.returncode, 2, bad)
        self.assertTrue(run.is_dir())
