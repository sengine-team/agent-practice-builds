from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import override

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "plugin/skills/setup-strict-checks/fixtures/custom-lint-replay"
)
FAULTY = "src/controllers/orders.ts"
RULE_ID = "local/no-db-in-controller"
REPAIR = (
    "Do not import a database client from a controller. "
    "Move the query into a service module and call that service from the controller."
)
ALLOW = (
    "src/services/orders.ts",
    "src/controllers/order-types.ts",
    "src/controllers/orders.test.ts",
)
GAPS = ["dynamic-import"]
ESLINT_LINE = "eslint --max-warnings 0 -f ./eslint-rules/replay-format.mjs ."
GIT_LS_LINE = "git ls-files '*.ts' | xargs eslint --max-warnings 0 -f ./eslint-rules/replay-format.mjs"


@dataclass(frozen=True)
class Replay:
    status: int
    output: str
    reason: str


def _run(
    cmd: list[str], cwd: Path, timeout: int = 120
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, check=False, timeout=timeout
    )


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise AssertionError(f"{path} is missing the expected text")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _field(text: str, name: str) -> str:
    match = re.search(
        rf'"{re.escape(name)}"\s*:\s*(true|false|\[.*?\])', text, re.DOTALL
    )
    if match is None or match.group(1) is None:
        raise AssertionError(f"ledger is missing {name}")
    return match.group(1)


def _string_list(text: str, name: str) -> list[str]:
    body = _field(text, name)
    if not body.startswith("["):
        raise AssertionError(f"{name} must be a list")
    return re.findall(r'"([^"\\]*)"', body)


def _ledger(path: Path) -> tuple[bool, list[str], list[str]]:
    text = path.read_text(encoding="utf-8")
    promoted = _field(text, "promoted")
    if promoted not in {"true", "false"}:
        raise AssertionError("ledger promoted must be a boolean")
    return (
        promoted == "true",
        _string_list(text, "false_positives"),
        _string_list(text, "gaps"),
    )


def _write_ledger(path: Path, false_positives: list[str], gaps: list[str]) -> None:
    payload = {"promoted": False, "false_positives": false_positives, "gaps": gaps}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _rule_is_error(config_text: str) -> bool:
    compact = "".join(config_text.split())
    marker = f'"{RULE_ID}":'
    return (
        f"{marker}[2" in compact
        or f"{marker}2" in compact
        or f'{marker}"error"' in compact
    )


def _config_reason(root: Path) -> str | None:
    if not any(root.glob("eslint.config.*")):
        return "eslint.config.* is missing"
    binary = root / "node_modules/.bin/eslint"
    printed = _run([str(binary), "--print-config", FAULTY], root)
    text = f"{printed.stdout}\n{printed.stderr}"
    if printed.stdout.strip() == "undefined" or "File ignored" in text:
        return "eslint --print-config says the file is ignored"
    if printed.returncode != 0:
        return (
            printed.stderr.strip()
            or printed.stdout.strip()
            or "eslint --print-config failed"
        )
    if not _rule_is_error(printed.stdout):
        return f"{RULE_ID} is not severity error"
    return None


def _preflight(root: Path) -> str | None:
    ignored = _run(["git", "check-ignore", "-q", "--", FAULTY], root)
    if ignored.returncode == 0:
        return "faulty path is gitignored"
    if ignored.returncode != 1:
        return f"git check-ignore failed: {ignored.stderr.strip()}"
    return _config_reason(root)


def _false_positives(root: Path, output: str) -> list[str]:
    hits = [path for path in ALLOW if path in output]
    if not hits:
        return []
    _promoted, current, gaps = _ledger(root / "ledger.json")
    for hit in hits:
        if hit not in current:
            current.append(hit)
    _write_ledger(root / "ledger.json", current, gaps)
    return hits


def replay(root: Path) -> Replay:
    reason = _preflight(root)
    if reason is not None:
        return Replay(1, "", reason)
    proc = _run(["just", "--justfile", str(root / "justfile"), "ci"], root)
    output = f"{proc.stdout}\n{proc.stderr}"
    hits = _false_positives(root, output)
    if hits:
        return Replay(1, output, f"false positive: {', '.join(hits)}")
    if proc.returncode != 0:
        return Replay(proc.returncode, output, output)
    return Replay(0, output, "")


class CustomLintReplayTests(unittest.TestCase):
    installed: Path

    @classmethod
    @override
    def setUpClass(cls) -> None:
        parent = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        cls.addClassCleanup(shutil.rmtree, parent, True)
        cls.installed = parent / "app"
        shutil.copytree(
            FIXTURE, cls.installed, ignore=shutil.ignore_patterns("node_modules")
        )
        proc = _run(["npm", "ci", "--ignore-scripts"], cls.installed, timeout=180)
        if proc.returncode != 0:
            raise AssertionError(proc.stdout + proc.stderr)

    def copy(self) -> Path:
        raw = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(raw.cleanup)
        dest = Path(raw.name) / "app"
        shutil.copytree(FIXTURE, dest, ignore=shutil.ignore_patterns("node_modules"))
        (dest / "node_modules").symlink_to(
            self.installed / "node_modules", target_is_directory=True
        )
        init = _run(["git", "init", "-q"], dest)
        if init.returncode != 0:
            raise AssertionError(init.stderr)
        return dest

    def test_ledger_stays_unpromoted_with_dynamic_import_gap(self) -> None:
        promoted, false_positives, gaps = _ledger(FIXTURE / "ledger.json")
        self.assertEqual((promoted, false_positives, gaps), (False, [], GAPS))
        rule = (FIXTURE / "eslint-rules/no-db-in-controller.mjs").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("ImportExpression", rule)

    def test_deny_case_fails_with_rule_id_and_repair_sentence(self) -> None:
        root = self.copy()
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn(f"{root / FAULTY}\n{RULE_ID}: {REPAIR}\n", result.output)
        for path in ALLOW:
            self.assertNotIn(path, result.output)
        promoted, false_positives, gaps = _ledger(root / "ledger.json")
        self.assertEqual((promoted, false_positives, gaps), (False, [], GAPS))

    def test_fixed_case_and_allow_cases_pass(self) -> None:
        root = self.copy()
        binary = str(root / "node_modules/.bin/eslint")
        formatter = "./eslint-rules/replay-format.mjs"
        for path in ALLOW:
            alone = _run([binary, "--max-warnings", "0", "-f", formatter, path], root)
            self.assertEqual(
                (alone.returncode, alone.stdout, alone.stderr), (0, "", ""), path
            )
        fixed = (root / "src/controllers/orders.fixed.ts").read_text(encoding="utf-8")
        (root / FAULTY).write_text(fixed, encoding="utf-8")
        result = replay(root)
        self.assertEqual((result.status, result.reason), (0, ""))
        promoted, false_positives, gaps = _ledger(root / "ledger.json")
        self.assertEqual((promoted, false_positives, gaps), (False, [], GAPS))

    def test_eslint_ignore_fails_closed(self) -> None:
        root = self.copy()
        _replace(
            root / "eslint.config.mjs",
            "{ ignores: [] }",
            '{ ignores: ["src/controllers/orders.ts"] }',
        )
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn("eslint --print-config says the file is ignored", result.reason)
        self.assertNotIn(REPAIR, result.output)

    def test_missing_config_fails_closed(self) -> None:
        root = self.copy()
        (root / "eslint.config.mjs").unlink()
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn("eslint.config.* is missing", result.reason)

    def test_removed_rule_fails_closed(self) -> None:
        root = self.copy()
        _replace(
            root / "eslint.config.mjs",
            '      "local/no-db-in-controller": "error",\n',
            "",
        )
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn(f"{RULE_ID} is not severity error", result.reason)

    def test_gitignored_faulty_path_fails_closed(self) -> None:
        root = self.copy()
        gitignore = root / ".gitignore"
        gitignore.write_text(
            gitignore.read_text(encoding="utf-8") + FAULTY + "\n", encoding="utf-8"
        )
        _replace(root / "package.json", ESLINT_LINE, GIT_LS_LINE)
        added = _run(["git", "add", "-A"], root)
        self.assertEqual(added.returncode, 0, added.stderr)
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn("faulty path is gitignored", result.reason)

    def test_allow_case_failure_blocks_promotion(self) -> None:
        root = self.copy()
        _replace(
            root / "eslint-rules/no-db-in-controller.mjs",
            "if (!isController(filename) || isControllerTest(filename)) {",
            "if (!isController(filename)) {",
        )
        result = replay(root)
        self.assertNotEqual(result.status, 0)
        self.assertIn("false positive: src/controllers/orders.test.ts", result.reason)
        promoted, false_positives, gaps = _ledger(root / "ledger.json")
        self.assertFalse(promoted)
        self.assertEqual(false_positives, ["src/controllers/orders.test.ts"])
        self.assertEqual(gaps, GAPS)
