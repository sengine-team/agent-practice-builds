"""Unit tests for scripts/test_roi.py (timing parsers, unittest runner, select-probe, and 2x2 ROI report)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts/test_roi.py"


def run_roi(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)


class TestRoiCliTests(unittest.TestCase):
    def test_timing_from_report_parsers_for_all_supported_formats(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            junit = root / "junit.xml"
            junit.write_text(
                '<testsuite><testcase file="tests/test_a.py" name="test_one" time="1.5"/>'
                '<testcase file="tests/test_b.py" name="test_two" time="0.2"><failure/></testcase></testsuite>\n',
                encoding="utf-8",
            )
            p_junit = run_roi("timing", "--from-report", str(junit))
            self.assertEqual(p_junit.returncode, 0, p_junit.stderr)
            d_junit = cast("dict[str, object]", json.loads(p_junit.stdout))
            self.assertEqual(d_junit["total_seconds"], 1.7)
            self.assertEqual(len(cast("list[object]", d_junit["by_file"])), 2)

            pytest_json = root / "pytest.json"
            pytest_json.write_text(
                json.dumps({"tests": [{"nodeid": "tests/test_p.py::test_x", "outcome": "passed", "setup": {"duration": 0.4}, "call": {"duration": 0.6}, "teardown": {"duration": 0.1}}]}),
                encoding="utf-8",
            )
            p_pj = run_roi("timing", "--from-report", str(pytest_json))
            self.assertEqual(p_pj.returncode, 0, p_pj.stderr)
            t0 = cast("list[dict[str, object]]", json.loads(p_pj.stdout)["tests"])[0]
            self.assertAlmostEqual(float(cast("float", t0["setup_s"])), 0.4, places=3)
            self.assertAlmostEqual(float(cast("float", t0["call_s"])), 0.6, places=3)

            vitest = root / "vitest.json"
            vitest.write_text(
                json.dumps({"testResults": [{"name": "src/a.test.ts", "assertionResults": [{"title": "adds", "duration": 250, "status": "passed"}]}]}),
                encoding="utf-8",
            )
            p_vt = run_roi("timing", "--from-report", str(vitest))
            self.assertEqual(p_vt.returncode, 0, p_vt.stderr)
            self.assertAlmostEqual(float(json.loads(p_vt.stdout)["total_seconds"]), 0.25, places=3)

            cargo = root / "cargo.txt"
            cargo.write_text("test parse::fast ... ok <0.012s>\ntest parse::slow ... ok <1.250s>\n", encoding="utf-8")
            p_cg = run_roi("timing", "--from-report", str(cargo), "--format", "cargo")
            self.assertEqual(p_cg.returncode, 0, p_cg.stderr)
            self.assertAlmostEqual(float(json.loads(p_cg.stdout)["total_seconds"]), 1.262, places=3)

            bats = root / "bats.txt"
            bats.write_text("ok 1 runs cleanly in 150ms\nok 2 finishes in 1.5s\n", encoding="utf-8")
            p_bt = run_roi("timing", "--from-report", str(bats))
            self.assertEqual(p_bt.returncode, 0, p_bt.stderr)
            self.assertAlmostEqual(float(json.loads(p_bt.stdout)["total_seconds"]), 1.65, places=3)

    def test_timing_live_unittest_runner(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = Path(tmp)
            (repo / "tests").mkdir()
            (repo / "tests/test_mini.py").write_text(
                "import unittest\nclass Mini(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1 + 1, 2)\n",
                encoding="utf-8",
            )
            proc = run_roi("timing", "--runner", "unittest", "--repo", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = cast("dict[str, object]", json.loads(proc.stdout))
            self.assertEqual(data["runner"], "unittest")
            self.assertEqual(len(cast("list[object]", data["tests"])), 1)
            self.assertEqual(cast("list[dict[str, object]]", data["by_file"])[0]["file"], "tests/test_mini.py")

    def test_select_probe_and_report_classify_all_four_quadrants(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            timing_path = root / "timing.json"
            timing_path.write_text(json.dumps({"schema": "test-roi-timing/v1", "runner": "pytest", "total_seconds": 8.4, "tests": [], "by_file": [{"file": "tests/test_q4.py", "test_count": 4, "total_s": 5.0, "max_s": 2.0, "p95_s": 2.0}, {"file": "tests/test_q2.py", "test_count": 6, "total_s": 3.0, "max_s": 1.0, "p95_s": 1.0}, {"file": "tests/test_q3.py", "test_count": 5, "total_s": 0.2, "max_s": 0.1, "p95_s": 0.1}, {"file": "tests/test_q1.py", "test_count": 8, "total_s": 0.2, "max_s": 0.05, "p95_s": 0.05}]}), encoding="utf-8")
            audit_path = root / "audit.json"
            audit_path.write_text(json.dumps({"files_scanned": 4, "findings": [{"path": "tests/test_q4.py", "line": 3, "lang": "python", "kind": "weak-assertion-only", "detail": "weak"}, {"path": "tests/test_q4.py", "line": 8, "lang": "python", "kind": "over-mocked", "detail": "mocks"}, {"path": "tests/test_q3.py", "line": 2, "lang": "python", "kind": "mock-only-assertion", "detail": "mock"}], "summary": {"total": 3, "by_kind": {}}}), encoding="utf-8")
            mutation_path = root / "mutation.json"
            mutation_path.write_text(json.dumps({"files": {"tests/test_q4.py": {"killed": 1, "total": 5}, "tests/test_q2.py": {"killed": 9, "total": 10}}}), encoding="utf-8")

            probe = run_roi("select-probe", "--timing", str(timing_path), "--audit", str(audit_path), "--top-slow", "2", "--top-smelly", "2", "--budget", "3")
            self.assertEqual(probe.returncode, 0, probe.stderr)
            targets = cast("list[dict[str, object]]", json.loads(probe.stdout)["targets"])
            self.assertEqual([t["file"] for t in targets], ["tests/test_q4.py", "tests/test_q2.py", "tests/test_q3.py"])
            self.assertEqual(targets[0]["reasons"], ["top-slow", "top-smelly"])

            rep_json = run_roi("report", "--timing", str(timing_path), "--audit", str(audit_path), "--mutation", str(mutation_path), "--json")
            self.assertEqual(rep_json.returncode, 0, rep_json.stderr)
            report = cast("dict[str, object]", json.loads(rep_json.stdout))
            quads = {str(r["file"]): str(r["quadrant"]) for r in cast("list[dict[str, object]]", report["files"])}
            self.assertEqual(quads, {"tests/test_q4.py": "Q4", "tests/test_q2.py": "Q2", "tests/test_q3.py": "Q3", "tests/test_q1.py": "Q1"})

            rep_md = run_roi("report", "--timing", str(timing_path), "--audit", str(audit_path), "--mutation", str(mutation_path))
            self.assertEqual(rep_md.returncode, 0, rep_md.stderr)
            self.assertIn("## Vital Signs", rep_md.stdout)
            self.assertIn("## 2x2 ROI Triage Table", rep_md.stdout)
            self.assertIn("Q4 (Slow & Low-Signal)", rep_md.stdout)
            self.assertIn("perf-hillclimb", rep_md.stdout)

            bad = run_roi("report")
            self.assertEqual(bad.returncode, 2)

    def test_percentile_nearest_rank_small_and_large_n(self) -> None:
        from scripts.test_roi.model import percentile

        self.assertEqual(percentile([], 0.95), 0.0)
        self.assertEqual(percentile([7.0], 0.95), 7.0)
        self.assertEqual(percentile([1.0, 10.0], 0.95), 10.0)
        self.assertEqual(percentile([1.0, 10.0], 0.50), 1.0)
        self.assertEqual(percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.95), 5.0)
        self.assertEqual(percentile([float(i) for i in range(1, 21)], 0.95), 19.0)
        self.assertEqual(percentile([float(i) for i in range(1, 101)], 0.95), 95.0)
        self.assertEqual(percentile([float(i) for i in range(1, 101)], 0.50), 50.0)

    def test_untimed_and_sleep_flakiness_never_land_in_q1(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            audit_path = root / "audit.json"
            audit_path.write_text(json.dumps({"files_scanned": 3, "findings": [{"path": "tests/test-flaky.bash", "line": 4, "lang": "bash", "kind": "sleep-flakiness", "detail": "sleep"}, {"path": "tests/test_timed_sleep.py", "line": 3, "lang": "python", "kind": "sleep-flakiness", "detail": "sleep"}], "metrics": {"files": [{"path": "tests/test-flaky.bash"}, {"path": "tests/test-clean.bash"}, {"path": "tests/test_timed_sleep.py"}]}}), encoding="utf-8")
            timing_path = root / "timing.json"
            timing_path.write_text(json.dumps({"schema": "test-roi-timing/v1", "runner": "pytest", "total_seconds": 0.1, "tests": [], "by_file": [{"file": "tests/test_timed_sleep.py", "test_count": 1, "total_s": 0.1, "max_s": 0.1, "p95_s": 0.1}]}), encoding="utf-8")

            untimed_json = cast("dict[str, object]", json.loads(run_roi("report", "--audit", str(audit_path), "--json").stdout))
            by_file = {str(r["file"]): r for r in cast("list[dict[str, object]]", untimed_json["files"])}
            self.assertIsNone(by_file["tests/test-flaky.bash"]["wall_s"])
            self.assertEqual(by_file["tests/test-flaky.bash"]["quadrant"], "Unmeasured")
            self.assertEqual(by_file["tests/test-flaky.bash"]["label"], "Smelly")
            self.assertEqual(by_file["tests/test-clean.bash"]["quadrant"], "Unmeasured")
            self.assertEqual(by_file["tests/test-clean.bash"]["label"], "Needs timing")

            untimed_md = run_roi("report", "--audit", str(audit_path)).stdout
            self.assertIn("unmeasured", untimed_md)
            self.assertIn("| — |", untimed_md)
            self.assertNotIn("0.00", untimed_md)

            mixed_json = cast("dict[str, object]", json.loads(run_roi("report", "--audit", str(audit_path), "--timing", str(timing_path), "--json").stdout))
            mixed = {str(r["file"]): r for r in cast("list[dict[str, object]]", mixed_json["files"])}
            self.assertEqual(mixed["tests/test_timed_sleep.py"]["quadrant"], "Q2")
            self.assertEqual(mixed["tests/test_timed_sleep.py"]["label"], "Flakiness/Speed Hazard")
            self.assertIsNone(mixed["tests/test-flaky.bash"]["wall_s"])
            self.assertNotEqual(mixed["tests/test-flaky.bash"]["quadrant"], "Q1")

    def test_timing_live_bash_runner(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = Path(tmp)
            (repo / "tests").mkdir()
            (repo / "tests/test-ok.bash").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            (repo / "tests/test-fail.bash").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
            (repo / "tests/helper.bash").write_text("#!/usr/bin/env bash\nexit 99\n", encoding="utf-8")
            proc = run_roi("timing", "--runner", "bash", "--repo", str(repo))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = cast("dict[str, object]", json.loads(proc.stdout))
            self.assertEqual(data["runner"], "bash")
            outcomes = {str(t["file"]): str(t["outcome"]) for t in cast("list[dict[str, object]]", data["tests"])}
            self.assertEqual(outcomes, {"tests/test-ok.bash": "passed", "tests/test-fail.bash": "failed"})
            for row in cast("list[dict[str, object]]", data["by_file"]):
                self.assertGreaterEqual(float(cast("float", row["total_s"])), 0.0)


if __name__ == "__main__":
    unittest.main()
