"""Tests for audit-profile usefulness smells and --metrics reporting."""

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


class AuditQualityTests(unittest.TestCase):
    def test_gate_profile_stays_backwards_compatible_while_audit_flags_usefulness_smells(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            sample = Path(tmp) / "test_quality.py"
            sample.write_text(
                "import pytest\nfrom unittest import mock\n\n"
                "def test_weak():\n    val = compute()\n    assert val is not None\n\n"
                "def test_mock_only():\n    m = mock.Mock()\n    m(1)\n    m.assert_called_once()\n\n"
                "def test_over_mocked_and_internal(monkeypatch):\n"
                "    a, b, c = mock.Mock(), mock.MagicMock(), mock.Mock()\n"
                "    monkeypatch.setattr(obj, '_secret', a)\n"
                "    assert (a, b, c) == (a, b, c)\n\n"
                "def test_conditional(flag):\n"
                "    if flag:\n        assert compute() == 1\n\n"
                "def test_broad_exc():\n"
                "    with pytest.raises(Exception):\n        boom()\n\n"
                "@pytest.mark.skip\n"
                "def test_skipped():\n    assert 1 == 2\n",
                encoding="utf-8",
            )
            gate_proc, gate_payload = run_audit("--profile", "gate", str(sample))
            self.assertEqual(gate_proc.returncode, 1)
            self.assertEqual(set(kinds(gate_payload)), {"tautological-assertion"})

            audit_proc, audit_payload = run_audit("--profile", "audit", "--metrics", str(sample))
            self.assertEqual(audit_proc.returncode, 1)
            found = set(kinds(audit_payload))
            for expected in ("weak-assertion-only", "mock-only-assertion", "over-mocked", "internal-mock", "conditional-assertion", "broad-exception-check", "unreasoned-skip"):
                self.assertIn(expected, found)
            metrics = cast("dict[str, object]", audit_payload["metrics"])
            totals = cast("dict[str, int]", metrics["totals"])
            self.assertEqual(totals["test_count"], 6)
            self.assertGreaterEqual(totals["mock_count"], 4)

    def test_happy_path_only_and_clean_error_checks(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            happy = Path(tmp) / "test_happy.py"
            happy.write_text("\n".join(f"def test_case_{i}():\n    assert run({i}) == {i}\n" for i in range(5)), encoding="utf-8")
            proc, payload = run_audit("--profile", "audit", str(happy))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("happy-path-only", kinds(payload))

            balanced = Path(tmp) / "test_balanced.py"
            balanced.write_text("import pytest\n" + "\n".join(f"def test_case_{i}():\n    assert run({i}) == {i}\n" for i in range(4)) + "\ndef test_rejects_bad():\n    with pytest.raises(ValueError, match='bad'):\n        run(-1)\n", encoding="utf-8")
            ok_proc, ok_payload = run_audit("--profile", "audit", str(balanced))
            self.assertEqual(ok_proc.returncode, 0, ok_payload)
            self.assertEqual(kinds(ok_payload), [])

    def test_non_python_unreasoned_skip_and_metrics_text(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            ts_file = Path(tmp) / "ui.test.ts"
            ts_file.write_text('it.skip("wip", () => { expect(1).toBe(2); });\n', encoding="utf-8")
            rs_file = Path(tmp) / "lib_test.rs"
            rs_file.write_text("#[test]\n#[ignore]\nfn later() { assert_eq!(1, 2); }\n", encoding="utf-8")
            proc, payload = run_audit("--profile", "audit", "--metrics", str(ts_file), str(rs_file))
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(kinds(payload).count("unreasoned-skip"), 2)
            txt = subprocess.run([sys.executable, "-B", str(SCRIPT), "--profile", "audit", "--metrics", "--exit-zero", str(ts_file)], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(txt.returncode, 0)
            self.assertIn("Metrics:", txt.stdout)

    def test_is_none_is_exact_while_is_not_none_is_weak_and_broad_negative_paths(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            exact_none = root / "test_none.py"
            exact_none.write_text("def test_missing():\n    assert lookup('x') is None\n\ndef test_weak():\n    assert lookup('y') is not None\n", encoding="utf-8")
            proc, payload = run_audit("--profile", "audit", str(exact_none))
            self.assertEqual(proc.returncode, 1)
            weak = [f for f in cast("list[dict[str, object]]", payload["findings"]) if f["kind"] == "weak-assertion-only"]
            self.assertEqual([f["line"] for f in weak], [4])

            happy_rc0 = root / "test_rc0.py"
            happy_rc0.write_text("\n".join(f"def test_ok_{i}():\n    assert run({i}).returncode == 0\n" for i in range(5)), encoding="utf-8")
            rc0_proc, rc0_payload = run_audit("--profile", "audit", str(happy_rc0))
            self.assertEqual(rc0_proc.returncode, 1)
            self.assertIn("happy-path-only", kinds(rc0_payload))

            neg_cases = [
                "assert check() == Result(ok=False)",
                "assert not check()",
                "assert run().returncode != 0",
                "assert run().exit_code == 2",
                "assert fetch().status == 'unavailable'",
                "assert 'timeout' in fetch().detail",
                "assert parse().error == 'invalid'",
                "assert submit().state == 'rejected'",
                "assert check_fail_case() == 1",
            ]
            base = "\n".join(f"def test_ok_{i}():\n    assert run({i}) == {i}\n" for i in range(4)) + "\n"
            neg_paths: list[str] = []
            for idx, line in enumerate(neg_cases):
                path = root / f"test_neg_{idx}.py"
                path.write_text(f"{base}def test_neg():\n    {line}\n", encoding="utf-8")
                neg_paths.append(str(path))
            n_proc, n_payload = run_audit("--profile", "audit", *neg_paths)
            self.assertEqual(n_payload["files_scanned"], len(neg_cases))
            self.assertNotIn("happy-path-only", kinds(n_payload), f"rc={n_proc.returncode}, findings={n_payload.get('findings')}")

    def test_python_false_positive_fixes_and_constant_tautologies(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            clean = root / "test_clean_edges.py"
            clean.write_text("def _assert_positive(val):\n    assert val > 0\n\ndef test_delegated_helper():\n    _assert_positive(5)\n\ndef test_nested_closure_not_counted():\n    def test_inner():\n        return 1\n    assert test_inner() == 1\n\ndef test_determinism_call_and_fake_clock(clock):\n    clock.sleep(1)\n    assert boot_id() == boot_id()\n", encoding="utf-8")
            clean_proc, clean_payload = run_audit(str(clean))
            self.assertEqual(clean_proc.returncode, 0, clean_payload)
            self.assertEqual(kinds(clean_payload), [])

            taut = root / "test_const_taut.py"
            taut.write_text("from time import sleep\n\ndef _assert_empty():\n    return None\n\ndef test_const_and_direct_sleep():\n    sleep(0.1)\n    assert not False\n    assert 1 < 2\n\ndef test_calls_empty_helper():\n    _assert_empty()\n", encoding="utf-8")
            taut_proc, taut_payload = run_audit(str(taut))
            self.assertEqual(taut_proc.returncode, 1)
            found = kinds(taut_payload)
            self.assertEqual(found.count("tautological-assertion"), 2)
            self.assertEqual(found.count("sleep-flakiness"), 1)
            self.assertEqual(found.count("assertionless-test"), 1)


if __name__ == "__main__":
    unittest.main()
