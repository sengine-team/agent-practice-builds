from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

from scripts.hillclimb import stats as ph

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts/perf_hillclimb.py"


def run_perf(repo: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = cast("dict[str, object]", json.loads(proc.stdout)) if proc.stdout.strip().startswith("{") else {}
    return proc, payload


def init_perf_repo(root: Path) -> Path:
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "config", "user.email", "test@example.com"],
        ["git", "config", "user.name", "Test User"],
    ):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True, text=True)
    (root / "metric.json").write_text('{"ms": 100.0}\n', encoding="utf-8")
    (root / "other.txt").write_text("orig\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "baseline"], cwd=root, check=True)
    return root


class PerfHillclimbTests(unittest.TestCase):
    def test_undecodable_state_is_named(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = init_perf_repo(Path(tmp))
            (bad := repo / "state.json").write_bytes(b'{"metric": "\xff"}')
            proc, _ = run_perf(repo, "report", "--state-file", str(bad))
            self.assertNotIn("Traceback", proc.stderr)
            self.assertIn(f"cannot read state file {bad}", proc.stderr)
            self.assertNotEqual(proc.returncode, 0)

    def test_statistics_and_win_rules(self) -> None:
        base = ph.compute_stats([100.0, 102.0, 101.0, 99.0, 103.0])
        self.assertAlmostEqual(base.median, 101.0)
        self.assertAlmostEqual(base.p95, 102.8)
        self.assertAlmostEqual(base.mad, 1.0)

        faster = ph.compute_stats([80.0, 81.0, 79.0, 80.5, 82.0])
        win = ph.compare_stats(base, faster, "lower", ph.Thresholds(2.0, 1.0, 5.0))
        self.assertTrue(win.won)
        self.assertGreater(win.improvement_pct, 19.0)

        noisy_base = ph.compute_stats([80.0, 100.0, 120.0, 100.0, 140.0])
        tiny_gain = ph.compute_stats([94.0, 95.0, 96.0, 95.0, 95.0])
        noisy_loss = ph.compare_stats(noisy_base, tiny_gain, "lower", ph.Thresholds(2.0, 1.0, 5.0))
        self.assertFalse(noisy_loss.won)
        self.assertIn("noise band", noisy_loss.reason)

        bad_tail = ph.compute_stats([80.0, 80.0, 80.0, 80.0, 150.0])
        tail_loss = ph.compare_stats(base, bad_tail, "lower", ph.Thresholds(2.0, 1.0, 5.0))
        self.assertFalse(tail_loss.won)
        self.assertIn("p95 regressed", tail_loss.reason)

        higher_win = ph.compare_stats(
            ph.compute_stats([100.0, 100.0, 100.0]),
            ph.compute_stats([125.0, 125.0, 125.0]),
            "higher",
            ph.Thresholds(2.0, 1.0, 5.0),
        )
        self.assertTrue(higher_win.won)
        self.assertAlmostEqual(higher_win.improvement_pct, 25.0)

    def test_baseline_keep_win_auto_revert_loss_and_report(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = init_perf_repo(Path(tmp))
            cmd = f"{sys.executable} -c 'from pathlib import Path; print(Path(\"metric.json\").read_text().strip())'"

            b_proc, b_out = run_perf(
                repo,
                "baseline",
                "--cmd",
                cmd,
                "--runs",
                "3",
                "--warmup",
                "0",
                "--metric-name",
                "latency_ms",
                "--metric-mode",
                "json-key",
                "--metric-key",
                "ms",
                "--json",
            )
            self.assertEqual(b_proc.returncode, 0)
            self.assertEqual(b_out["status"], "baseline_recorded")

            (repo / "metric.json").write_text('{"ms": 115.0}\n', encoding="utf-8")
            (repo / "untracked.note").write_text("keep me\n", encoding="utf-8")
            lose_proc, lose_out = run_perf(
                repo,
                "evaluate",
                "--hypothesis",
                "bad cache layer",
                "--json",
            )
            self.assertEqual(lose_proc.returncode, 1)
            self.assertEqual(lose_out["decision"], "reverted")
            self.assertEqual(lose_out["reverted_files"], ["metric.json"])
            self.assertEqual((repo / "metric.json").read_text(encoding="utf-8").strip(), '{"ms": 100.0}')
            self.assertTrue((repo / "untracked.note").is_file())

            (repo / "metric.json").write_text('{"ms": 60.0}\n', encoding="utf-8")
            chk_fail, chk_out = run_perf(
                repo,
                "evaluate",
                "--hypothesis",
                "fast but breaks tests",
                "--check-cmd",
                f"{sys.executable} -c 'import sys; sys.exit(1)'",
                "--json",
            )
            self.assertEqual(chk_fail.returncode, 1)
            self.assertEqual(chk_out["decision"], "reverted")
            self.assertEqual((repo / "metric.json").read_text(encoding="utf-8").strip(), '{"ms": 100.0}')

            (repo / "metric.json").write_text('{"ms": 75.0}\n', encoding="utf-8")
            win_proc, win_out = run_perf(
                repo,
                "evaluate",
                "--hypothesis",
                "precompute lookup table",
                "--check-cmd",
                f"{sys.executable} -c 'import sys; sys.exit(0)'",
                "--json",
            )
            self.assertEqual(win_proc.returncode, 0)
            self.assertEqual(win_out["decision"], "kept")
            self.assertEqual((repo / "metric.json").read_text(encoding="utf-8").strip(), '{"ms": 75.0}')

            rep_proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), "report"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(rep_proc.returncode, 0)
            self.assertIn("precompute lookup table", rep_proc.stdout)
            self.assertIn("bad cache layer", rep_proc.stdout)
            self.assertIn("reverted", rep_proc.stdout)

    def test_compare_regex_wall_no_revert_and_validation(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = init_perf_repo(Path(tmp))
            base_cmd = f"{sys.executable} -c 'print(\"score=100.0 ms\")'"
            cand_cmd = f"{sys.executable} -c 'print(\"score=70.0 ms\")'"

            cmp_proc, cmp_out = run_perf(
                repo,
                "compare",
                "--baseline-cmd",
                base_cmd,
                "--candidate-cmd",
                cand_cmd,
                "--runs",
                "4",
                "--warmup",
                "1",
                "--interleave",
                "--metric-mode",
                "regex",
                "--metric-regex",
                r"score=([0-9.]+)",
                "--json",
            )
            self.assertEqual(cmp_proc.returncode, 0)
            comp = cast("dict[str, object]", cmp_out["comparison"])
            self.assertTrue(bool(comp["won"]))

            wall_proc, _ = run_perf(
                repo,
                "baseline",
                "--cmd",
                f"{sys.executable} -c 'pass'",
                "--runs",
                "3",
                "--warmup",
                "0",
                "--json",
            )
            self.assertEqual(wall_proc.returncode, 0)

            (repo / "other.txt").write_text("edited\n", encoding="utf-8")
            no_rev, no_rev_out = run_perf(
                repo,
                "evaluate",
                "--hypothesis",
                "dry run rejection",
                "--cmd",
                f"{sys.executable} -c 'import sys; sys.exit(1)'",
                "--no-revert",
                "--json",
            )
            self.assertEqual(no_rev.returncode, 1)
            self.assertEqual(no_rev_out["decision"], "rejected_no_revert")
            self.assertEqual((repo / "other.txt").read_text(encoding="utf-8"), "edited\n")

            bad_runs, _ = run_perf(repo, "baseline", "--cmd", "true", "--runs", "2")
            self.assertEqual(bad_runs.returncode, 2)


if __name__ == "__main__":
    unittest.main()
