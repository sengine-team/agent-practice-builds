"""Tests for audit-profile speed-hazard smells and --include-helpers discovery."""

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
SCRIPT = REPO_ROOT / "scripts/audit_tests.py"


def run_audit(*args: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--json", *args], cwd=REPO_ROOT, capture_output=True, text=True)
    payload = cast("dict[str, object]", json.loads(proc.stdout)) if proc.stdout.strip().startswith("{") else {}
    return proc, payload


def kinds(payload: dict[str, object]) -> list[str]:
    return [str(item["kind"]) for item in cast("list[dict[str, object]]", payload.get("findings", []))]


class AuditSpeedTests(unittest.TestCase):
    def test_python_speed_hazards_and_parallel_blockers(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            slow = Path(tmp) / "test_slow.py"
            slow.write_text(
                "import os, subprocess, pytest\n\n"
                "@pytest.fixture\n"
                "def heavy_repo(tmp_path):\n"
                "    subprocess.run(['git', 'init', str(tmp_path)], check=True)\n"
                "    return tmp_path\n\n"
                "def test_spams(heavy_repo):\n"
                "    for _ in range(1):\n"
                "        subprocess.run(['git', 'init', 'a'])\n"
                "        subprocess.run(['git', 'init', 'b'])\n"
                "        subprocess.run(['echo', '1'])\n"
                "        subprocess.run(['echo', '2'])\n"
                "    os.environ['GLOBAL_FLAG'] = '1'\n"
                "    os.chdir(heavy_repo)\n"
                "    scratch = '/tmp/fixed-test-file'\n"
                "    assert scratch.startswith('/tmp/')\n",
                encoding="utf-8",
            )
            proc, payload = run_audit("--profile", "audit", str(slow))
            self.assertEqual(proc.returncode, 1)
            found = kinds(payload)
            self.assertIn("subprocess-spam", found)
            self.assertIn("git-init-spam", found)
            self.assertIn("fixture-scope-waste", found)
            self.assertEqual(found.count("parallel-blocker"), 3)

    def test_include_helpers_scans_conftest_and_fixture_files(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            tests_dir = Path(tmp) / "tests"
            tests_dir.mkdir()
            (tests_dir / "conftest.py").write_text(
                "import os, subprocess, pytest\n\n"
                "@pytest.fixture\n"
                "def shared_env():\n"
                "    subprocess.run(['echo', 'hi'])\n"
                "    os.environ['LEAK'] = '1'\n",
                encoding="utf-8",
            )
            (tests_dir / "test_ok.py").write_text("def test_ok():\n    assert 2 + 2 == 4\n", encoding="utf-8")

            without_proc, without_payload = run_audit("--profile", "audit", str(tests_dir))
            self.assertEqual(without_proc.returncode, 0)
            self.assertEqual(without_payload["files_scanned"], 1)

            with_proc, with_payload = run_audit("--profile", "audit", "--include-helpers", str(tests_dir))
            self.assertEqual(with_proc.returncode, 1)
            self.assertEqual(with_payload["files_scanned"], 2)
            found = set(kinds(with_payload))
            self.assertIn("fixture-scope-waste", found)
            self.assertIn("parallel-blocker", found)

    def test_bash_git_init_spam_and_hardcoded_tmp(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            bats = Path(tmp) / "test_repo.bats"
            bats.write_text(
                '@test "many inits" {\n'
                "  git init a\n  git init b\n  git init c\n"
                '  out="/tmp/shared-out"\n'
                '  [ -n "$out" ]\n}\n',
                encoding="utf-8",
            )
            proc, payload = run_audit("--profile", "audit", str(bats))
            self.assertEqual(proc.returncode, 1)
            found = set(kinds(payload))
            self.assertIn("git-init-spam", found)
            self.assertIn("parallel-blocker", found)

    def test_bash_metrics_sleep_count_matches_sleep_flakiness(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            script = Path(tmp) / "test-wait.bash"
            script.write_text(
                "#!/usr/bin/env bash\n"
                "# sleep 5 in comment must not count\n"
                "test_wait() {\n"
                "  sleep 0.1\n"
                "  sleep 1\n"
                '  [ "a" = "b" ]\n'
                "}\n",
                encoding="utf-8",
            )
            proc, payload = run_audit("--profile", "audit", "--metrics", str(script))
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(kinds(payload).count("sleep-flakiness"), 2)
            metrics = cast("dict[str, object]", payload["metrics"])
            file_row = cast("list[dict[str, object]]", metrics["files"])[0]
            totals = cast("dict[str, int]", metrics["totals"])
            self.assertEqual(file_row["sleep_count"], 2)
            self.assertEqual(totals["sleep_count"], 2)


if __name__ == "__main__":
    unittest.main()
