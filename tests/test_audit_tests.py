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


def run_audit(*args: str, cwd: Path | None = None) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--json", *args], cwd=cwd or REPO_ROOT, capture_output=True, text=True)
    payload = cast("dict[str, object]", json.loads(proc.stdout)) if proc.stdout.strip().startswith("{") else {}
    return proc, payload


def kinds_from(payload: dict[str, object]) -> list[str]:
    return [str(item["kind"]) for item in cast("list[dict[str, object]]", payload.get("findings", []))]


class AuditTestsSuite(unittest.TestCase):
    def test_python_detects_all_four_smells_and_accepts_clean_tests(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            smelly = root / "test_smelly.py"
            smelly.write_text("import time\nimport unittest\n\ndef test_empty():\n    x = 1 + 1\n\ndef test_sleepy():\n    time.sleep(0.1)\n    assert 1 == 2\n\ndef test_tautologies():\n    x = 5\n    assert True\n    assert x == x\n    assert x or True\n    assert len([1]) >= 0\n    assert isinstance(x, object)\n\nclass C(unittest.TestCase):\n    def test_ut(self):\n        self.assertTrue(True)\n        self.assertEqual(x, x)\n", encoding="utf-8")
            proc, payload = run_audit("--max-lines", "10", "--max-tests", "3", str(smelly))
            self.assertEqual(proc.returncode, 1)
            found = kinds_from(payload)
            self.assertIn("monolithic-file", found)
            self.assertIn("assertionless-test", found)
            self.assertIn("sleep-flakiness", found)
            self.assertEqual(found.count("tautological-assertion"), 7)

            clean = root / "test_clean.py"
            clean.write_text("import pytest\n\ndef test_real():\n    result = 2 + 2\n    assert result == 4\n\ndef test_raises():\n    with pytest.raises(ValueError):\n        int('bad')\n", encoding="utf-8")
            clean_proc, clean_payload = run_audit(str(clean))
            self.assertEqual(clean_proc.returncode, 0)
            self.assertEqual(kinds_from(clean_payload), [])

    def test_bash_detects_smells_and_ignores_comments(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            smelly = root / "test_cli.bats"
            smelly.write_text('@test "no assertion" {\n  echo "hello"\n}\n@test "sleep and tautology" {\n  sleep 1\n  [ 1 -eq 1 ]\n  assert_equal "$x" "$x"\n  assert_success || true\n}\n', encoding="utf-8")
            proc, payload = run_audit("--max-tests", "1", str(smelly))
            self.assertEqual(proc.returncode, 1)
            found = kinds_from(payload)
            self.assertIn("monolithic-file", found)
            self.assertIn("assertionless-test", found)
            self.assertIn("sleep-flakiness", found)
            self.assertEqual(found.count("tautological-assertion"), 3)

            clean = root / "test_ok.bats"
            clean.write_text('# sleep 5 in comment is ignored\n@test "checks status" {\n  run true\n  [ "$status" -eq 0 ]\n}\n', encoding="utf-8")
            clean_proc, clean_payload = run_audit(str(clean))
            self.assertEqual(clean_proc.returncode, 0)
            self.assertEqual(kinds_from(clean_payload), [])

    def test_typescript_detects_smells_and_skips_todo_and_comments(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            smelly = root / "widget.test.ts"
            smelly.write_text('test("no assert", () => {\n  const x = 1;\n});\nit("flaky and tautological", async () => {\n  await new Promise((r) => setTimeout(r, 50));\n  expect(val).toBe(val);\n  expect(true).toBeTruthy();\n  assert.strictEqual(a, a);\n});\n', encoding="utf-8")
            proc, payload = run_audit("--max-tests", "1", str(smelly))
            self.assertEqual(proc.returncode, 1)
            found = kinds_from(payload)
            self.assertIn("monolithic-file", found)
            self.assertIn("assertionless-test", found)
            self.assertIn("sleep-flakiness", found)
            self.assertEqual(found.count("tautological-assertion"), 3)

            clean = root / "clean.spec.ts"
            clean.write_text('// setTimeout(fn, 10) and expect(true).toBeTruthy()\n/* assert(true) */\ntest.todo("pending");\nit("adds", () => {\n  expect(add(1, 2)).toBe(3);\n});\n', encoding="utf-8")
            clean_proc, clean_payload = run_audit(str(clean))
            self.assertEqual(clean_proc.returncode, 0)
            self.assertEqual(kinds_from(clean_payload), [])

    def test_typescript_timeout_config_multiline_and_helpers_avoid_false_positives(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            clean = root / "playwright.spec.ts"
            clean.write_text(
                'const check = (s: string) => /foo/.test(s) || re.test(s);\n'
                'test("single-line fixture", async ({ page }) => {\n  test.setTimeout(180_000);\n  jest.setTimeout(10_000);\n  vi.setConfig({ testTimeout: 10_000 });\n  socket.setTimeout(5_000);\n  await expect(page.getByTestId("ok")).toBeVisible();\n});\n'
                'test(\n  "multiline fixture",\n  async ({\n    page,\n  }) => {\n    await expect(page).toHaveTitle("ok");\n  },\n);\n'
                'it(\n  "opts object",\n  { timeout: 15_000 },\n  async () => {\n    const r = /[^}]+/.exec("a");\n    expect(r).toBeTruthy();\n  },\n);\n'
                'it.each([null, { a: 1 }])(\n  "each %j",\n  (v) => {\n    expectClassDefined(v);\n  },\n);\n',
                encoding="utf-8",
            )
            clean_proc, clean_payload = run_audit("--profile", "audit", "--metrics", str(clean))
            self.assertEqual(clean_proc.returncode, 0, clean_payload)
            self.assertEqual(kinds_from(clean_payload), [])
            totals = cast("dict[str, int]", cast("dict[str, object]", clean_payload["metrics"])["totals"])
            self.assertEqual(totals["test_count"], 4)
            self.assertEqual(totals["sleep_count"], 0)

            smelly = root / "real_smells.spec.ts"
            smelly.write_text(
                'test(\n  "empty multiline",\n  async ({\n    page,\n  }) => {\n    await page.waitForTimeout(250);\n    const expected = [1];\n    void expected.length;\n  },\n);\n'
                'it.each([1, 2])("empty each", async () => {\n  await new Promise((r) => setTimeout(r, 50));\n  window.setTimeout(() => {}, 10);\n  globalThis.setTimeout(() => {}, 10);\n});\n',
                encoding="utf-8",
            )
            bad_proc, bad_payload = run_audit(str(smelly))
            self.assertEqual(bad_proc.returncode, 1)
            found = kinds_from(bad_payload)
            self.assertEqual(found.count("assertionless-test"), 2)
            self.assertEqual(found.count("sleep-flakiness"), 4)

    def test_rust_detects_smells_helpers_expect_and_cfg_test_modules(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            smelly = root / "tests/integration.rs"
            smelly.parent.mkdir(parents=True)
            smelly.write_text(
                "fn noop_helper() { let _x = 1; }\n"
                "fn check_inner(v: i32) { assert!(v > 0); }\n"
                "fn check_outer(v: i32) { check_inner(v); }\n"
                "#[test]\nfn empty_case() {\n    let _x = 1;\n}\n"
                "#[test]\nfn assert_nothing() {\n    noop_helper();\n}\n"
                "#[test]\nfn via_helpers_and_expect() {\n    assert_bounded(1);\n}\n"
                "#[test]\nfn via_expect() {\n    parse().expect(\"valid\");\n}\n"
                "#[test]\nfn via_transitive_helper() {\n    check_outer(1);\n}\n"
                "#[tokio::test]\nasync fn flaky_case() {\n    tokio::time::sleep(dur).await;\n    assert!(true);\n    assert_eq!(x, x);\n    assert!(v.len() >= 0);\n}\n"
                "#[test]\n#[should_panic]\nfn expected_panic() {\n    panic_fn();\n}\n",
                encoding="utf-8",
            )
            proc, payload = run_audit("--max-tests", "6", str(smelly))
            self.assertEqual(proc.returncode, 1)
            found = kinds_from(payload)
            self.assertIn("monolithic-file", found)
            self.assertEqual(found.count("assertionless-test"), 2)
            self.assertIn("sleep-flakiness", found)
            self.assertEqual(found.count("tautological-assertion"), 3)

            inline = root / "src/lib.rs"
            inline.parent.mkdir(parents=True)
            prod_lines = "\n".join(f"pub fn f{i}() -> i32 {{ {i} }}" for i in range(25))
            inline.write_text(prod_lines + "\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn ok() {\n        assert_eq!(super::f1(), 1);\n    }\n}\n", encoding="utf-8")
            inline_proc, inline_payload = run_audit("--max-lines", "15", str(root / "src"))
            self.assertEqual(inline_proc.returncode, 0)
            self.assertEqual(inline_payload["files_scanned"], 1)
            self.assertEqual(kinds_from(inline_payload), [])

    def test_discovery_filters_excluded_dirs_exit_zero_and_errors(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/fixture_helper.py").write_text("import time\ntime.sleep(1)\n", encoding="utf-8")
            for skip in ("node_modules", ".cache", "third-party", "third_party", "vendor", "vendored"):
                (root / skip).mkdir()
                (root / skip / "bad.test.ts").write_text('it("x", () => {});\n', encoding="utf-8")
            (root / "tests/test_bad.py").write_text("def test_noop():\n    pass\n", encoding="utf-8")
            (root / "tests/unit.test.ts").write_text('it("noop", () => {});\n', encoding="utf-8")

            only_ts, ts_payload = run_audit("--lang", "ts", str(root))
            self.assertEqual(only_ts.returncode, 1)
            self.assertEqual(ts_payload["files_scanned"], 1)
            explicit_cache, cache_payload = run_audit(str(root / ".cache/bad.test.ts"))
            self.assertEqual(explicit_cache.returncode, 1)
            self.assertEqual(cache_payload["files_scanned"], 1)

            advisory, adv_payload = run_audit("--exit-zero", str(root))
            self.assertEqual(advisory.returncode, 0)
            self.assertEqual(adv_payload["files_scanned"], 2)

            text_proc = subprocess.run([sys.executable, "-B", str(SCRIPT), str(root)], capture_output=True, text=True)
            self.assertEqual(text_proc.returncode, 1)
            self.assertIn("[assertionless-test]", text_proc.stdout)

            bad_args, _ = run_audit("--max-lines", "0", str(root))
            self.assertEqual(bad_args.returncode, 2)
            missing, _ = run_audit(str(root / "does-not-exist"))
            self.assertEqual(missing.returncode, 2)
