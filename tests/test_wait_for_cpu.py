from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/wait-for-cpu"
MOCK_SLEEP = '#!/bin/sh\nprintf "%s\\n" "$1" >>"$LOG"\ni=$(($(cat "$IDX") + 1))\nprintf "%s" "$i" >"$IDX"\n[ -f "$DIR/$i.stat" ] && cp "$DIR/$i.stat" "$STAT"\n'


def stat(busy: int, idle: int, iowait: int = 0, guest: int = 0) -> str:
    return f"cpu  {busy} 0 0 {idle} {iowait} 0 0 0 {guest} 0\ncpu0 {busy} 0 0 {idle}\n"


class WaitForCpuTests(unittest.TestCase):
    def run_gate(self, samples: list[str], *args: str, stat_override: Path | None = None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root, stat_path = Path(tmp), stat_override or (Path(tmp) / "proc_stat")
            for i, text in enumerate(samples):
                (root / f"{i}.stat").write_text(text, newline="\n")
            if stat_override is None and samples:
                stat_path.write_text(samples[0], newline="\n")
            log, idx, sleeper = root / "sleeps.log", root / "idx", root / "sleep.sh"
            idx.write_text("0")
            sleeper.write_text(MOCK_SLEEP, newline="\n")
            sleeper.chmod(0o755)
            env = os.environ | {"WAIT_FOR_CPU_PROC_STAT": stat_path.as_posix(), "WAIT_FOR_CPU_SLEEP_CMD": sleeper.as_posix(), "LOG": log.as_posix(), "IDX": idx.as_posix(), "DIR": root.as_posix(), "STAT": stat_path.as_posix()}
            proc = subprocess.run(["sh", str(SCRIPT), *args], env=env, capture_output=True, text=True)
            return proc, (log.read_text().splitlines() if log.exists() else [])

    def test_below_threshold_and_stat_accounting(self) -> None:
        for name, samples in (("below", [stat(100, 100), stat(150, 150)]), ("iowait_guest", [stat(100, 100, 10), stat(180, 110, 20, 50)]), ("zero", [stat(100, 100), stat(100, 100)]), ("dip", [stat(100, 100, 50), stat(150, 160, 40)])):
            with self.subTest(name=name):
                proc, sleeps = self.run_gate(samples)
                self.assertEqual((proc.returncode, proc.stderr, sleeps), (0, "", ["15"]))

    def test_polls_until_below_threshold_and_execs_command(self) -> None:
        samples = [stat(0, 0), stat(90, 10), stat(100, 100), stat(185, 115), stat(200, 200), stat(240, 260)]
        proc, sleeps = self.run_gate(samples, "--", "sh", "-c", 'printf "%s\\n" "$1"', "_", "ok arg")
        self.assertEqual((proc.returncode, proc.stdout, sleeps), (0, "ok arg\n", ["15", "30", "15", "30", "15"]))
        self.assertIn("waiting 30s (60s/300s)", proc.stderr)
        self.assertIn("40.0% < 85% after 60s wait; proceeding", proc.stderr)

    def test_max_wait_clamps_poll_and_timeout_modes(self) -> None:
        hot = [stat(0, 0), stat(95, 5), stat(100, 10), stat(195, 15), stat(200, 20), stat(295, 25)]
        proc, sleeps = self.run_gate(hot, "--threshold=80", "--window=5", "--poll=10", "--max-wait=15")
        self.assertEqual((proc.returncode, sleeps), (0, ["5", "10", "5", "5", "5"]))
        self.assertIn("max-wait 15s reached (CPU 95.0% >= 80%); proceeding", proc.stderr)
        fail, fail_sleeps = self.run_gate(hot, "--threshold", "80", "--window", "5", "--poll", "10", "--max-wait", "15", "--fail-on-timeout")
        self.assertEqual((fail.returncode, fail_sleeps), (124, ["5", "10", "5", "5", "5"]))
        self.assertIn("aborting", fail.stderr)
        self.assertEqual(self.run_gate(hot[:2], "--max-wait", "0", "--fail-on-timeout")[0].returncode, 124)

    def test_help_invalid_args_and_bad_proc_stat(self) -> None:
        help_proc, _ = self.run_gate([], "--help")
        self.assertEqual((help_proc.returncode, "Usage: wait-for-cpu" in help_proc.stdout), (0, True))
        for bad in (("--unknown",), ("--threshold",), ("--threshold", "101"), ("--threshold", "-1"), ("--window", "0"), ("--poll", "0"), ("--max-wait", "-1"), ("--threshold", "abc")):
            self.assertEqual(self.run_gate([], *bad)[0].returncode, 2)
        for text in ("intr 1 2 3\n", "cpu a b c d\n"):
            self.assertEqual(self.run_gate([text])[0].returncode, 1)
        self.assertEqual(self.run_gate([], stat_override=Path("/nonexistent/proc/stat"))[0].returncode, 1)
