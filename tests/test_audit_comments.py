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
SCRIPT = REPO_ROOT / "scripts/audit_comments.py"


def run_comment_audit(*args: str, cwd: Path | None = None) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "--json", *args],
        cwd=cwd or REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = cast("dict[str, object]", json.loads(proc.stdout)) if proc.stdout.strip().startswith("{") else {}
    return proc, payload


def finding_pairs(payload: dict[str, object]) -> list[tuple[str, int, str]]:
    items = cast("list[dict[str, object]]", payload.get("findings", []))
    return [(str(item["path"]), int(cast("int", item["line"])), str(item["kind"])) for item in items]


def init_repo(root: Path) -> None:
    for cmd in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "config", "user.email", "test@example.com"],
        ["git", "config", "user.name", "Test User"],
    ):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True, text=True)


class AuditCommentsTests(unittest.TestCase):
    def test_python_slop_detection_and_why_preservation(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            target = Path(tmp) / "sample.py"
            target.write_text(
                "#!/usr/bin/env python3\n"
                "# coding: utf-8\n"
                "# === helpers ===\n"
                "# validate input\n"
                "def compute(items):\n"
                "    # fixed #123\n"
                "    # HACK probably fine for now\n"
                "    # old_val = compute(items)\n"
                "    total_count = 0  # total count\n"
                "    # Keep sorted order because downstream binary search requires monotonic keys.\n"
                "    msg = '# not a comment inside string'\n"
                "    return total_count + len(msg)  # noqa: SIM100\n",
                encoding="utf-8",
            )
            proc, payload = run_comment_audit(str(target))
            self.assertEqual(proc.returncode, 1)
            by_line = {line: kind for _, line, kind in finding_pairs(payload)}
            self.assertEqual(by_line.get(3), "narrating-comment")
            self.assertEqual(by_line.get(4), "narrating-comment")
            self.assertEqual(by_line.get(6), "changelog-comment")
            self.assertEqual(by_line.get(7), "hedging-comment")
            self.assertEqual(by_line.get(8), "commented-out-code")
            self.assertEqual(by_line.get(9), "restating-comment")
            self.assertNotIn(1, by_line)
            self.assertNotIn(2, by_line)
            self.assertNotIn(10, by_line)
            self.assertNotIn(11, by_line)
            self.assertNotIn(12, by_line)

    def test_shell_cfamily_and_lua_extraction(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            sh_file = root / "tool.sh"
            sh_file.write_text(
                "#!/bin/sh\n"
                "# shellcheck disable=SC2034\n"
                "# create directory\n"
                "echo '# literal hash'\n"
                "# Must quote paths because POSIX word-splitting breaks spaces.\n",
                encoding="utf-8",
            )
            ts_file = root / "app.ts"
            ts_file.write_text(
                "/** Public API contract. */\n"
                "// added for ticket\n"
                "// const oldVal = 42;\n"
                "const url = 'https://example.test//not-comment';\n"
                "// Workaround for Safari focus race.\n"
                "export const v = url;\n",
                encoding="utf-8",
            )
            lua_file = root / "mod.lua"
            lua_file.write_text(
                "-- return result\n"
                "local s = '-- string literal'\n"
                "return s\n",
                encoding="utf-8",
            )
            proc, payload = run_comment_audit(str(root))
            self.assertEqual(proc.returncode, 1)
            pairs = finding_pairs(payload)
            kinds_by_name = {(Path(p).name, ln): kind for p, ln, kind in pairs}
            self.assertEqual(kinds_by_name, {
                ("tool.sh", 3): "narrating-comment",
                ("app.ts", 2): "changelog-comment",
                ("app.ts", 3): "commented-out-code",
                ("mod.lua", 1): "narrating-comment",
            })

    def test_diff_changed_lines_and_tests_only_scoping(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "src").mkdir()
            (repo / "tests").mkdir()
            (repo / "src/untouched.py").write_text("# validate input\nx = 1\n", encoding="utf-8")
            (repo / "src/app.py").write_text("# validate input\ndef f():\n    return 1\n", encoding="utf-8")
            (repo / "tests/test_app.py").write_text("def test_ok():\n    assert 1 == 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo, check=True)

            (repo / "src/app.py").write_text(
                "# validate input\ndef f():\n    # fixed #99\n    return 2\n",
                encoding="utf-8",
            )
            (repo / "tests/test_app.py").write_text(
                "def test_ok():\n    # check result\n    assert 2 == 2\n",
                encoding="utf-8",
            )
            (repo / "src/new_untracked.py").write_text("# HACK quick fix\nval = 3\n", encoding="utf-8")

            proc_diff, payload_diff = run_comment_audit("--repo", str(repo), "--diff")
            self.assertEqual(proc_diff.returncode, 1)
            paths_diff = {p for p, _, _ in finding_pairs(payload_diff)}
            self.assertEqual(paths_diff, {"src/app.py", "tests/test_app.py"})

            proc_lines, payload_lines = run_comment_audit("--repo", str(repo), "--diff", "--changed-lines")
            self.assertEqual(proc_lines.returncode, 1)
            self.assertEqual(finding_pairs(payload_lines), [
                ("src/app.py", 3, "changelog-comment"),
                ("tests/test_app.py", 2, "narrating-comment"),
            ])

            proc_tests, payload_tests = run_comment_audit("--repo", str(repo), "--diff", "--tests-only")
            self.assertEqual(proc_tests.returncode, 1)
            self.assertEqual(finding_pairs(payload_tests), [("tests/test_app.py", 2, "narrating-comment")])

            proc_untracked, payload_untracked = run_comment_audit("--repo", str(repo), "--diff", "--include-untracked")
            self.assertEqual(proc_untracked.returncode, 1)
            self.assertIn("src/new_untracked.py", {p for p, _, _ in finding_pairs(payload_untracked)})

    def test_base_ref_exit_zero_and_error_handling(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo, check=True)
            subprocess.run(["git", "checkout", "-q", "-b", "feature"], cwd=repo, check=True)
            (repo / "app.py").write_text("# loop over items\nx = 2\n", encoding="utf-8")
            subprocess.run(["git", "commit", "-q", "-am", "feature change"], cwd=repo, check=True)

            proc, payload = run_comment_audit("--repo", str(repo), "--base", "main", "--committed-only", "--exit-zero")
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(finding_pairs(payload), [("app.py", 1, "narrating-comment")])

            bad_ref, _ = run_comment_audit("--repo", str(repo), "--base", "no-such-ref")
            self.assertEqual(bad_ref.returncode, 2)

            bad_path, _ = run_comment_audit(str(repo / "missing.py"))
            self.assertEqual(bad_path.returncode, 2)


if __name__ == "__main__":
    unittest.main()
