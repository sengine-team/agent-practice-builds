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
SCRIPT = REPO_ROOT / "scripts/review_harness.py"


def run_harness(repo: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = cast("dict[str, object]", json.loads(proc.stdout)) if proc.stdout.strip().startswith("{") else {}
    return proc, payload


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def make_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Test User")
    (root / "AGENTS.md").write_text("# Base rules\nNo shortcuts.\n", encoding="utf-8")
    (root / "pkg").mkdir()
    (root / "pkg/AGENTS.md").write_text("# Pkg base rules\n", encoding="utf-8")
    (root / "pkg/mod.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "initial")
    git(root, "checkout", "-q", "-b", "feat/demo")
    return root


class ReviewHarnessTests(unittest.TestCase):
    def test_undecodable_state_or_findings_are_named(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = make_repo(Path(tmp) / "repo")
            (bad := Path(tmp) / "bad.json").write_bytes(b'{"tier": "\xff"}')
            for args, label in (
                (("status", "--state-file", str(bad)), "state file"),
                (("record", "--base", "main", "--model", "m", "--state-file", str(Path(tmp) / "state.json"), "--findings-json", str(bad)), "findings"),
                (("record", "--base", "main", "--model", "m", "--state-file", str(Path(tmp) / "state.json"), "--findings-json", str(bad) + ".missing"), "findings"),
            ):
                with self.subTest(args=args):
                    proc, _ = run_harness(repo, *args)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertIn(f"cannot read {label} {bad}", proc.stderr)
                    self.assertNotEqual(proc.returncode, 0)

    def test_reset_says_whether_a_state_file_was_there(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = make_repo(Path(tmp) / "repo")
            state = Path(tmp) / "state.json"
            state.write_text("{}", encoding="utf-8")
            outputs = [run_harness(repo, "reset", "--state-file", str(state))[0].stdout for _ in range(2)]
            self.assertEqual(outputs, [f"Removed {state}\n", f"No state file at {state}\n"])

    def test_tier_selection_and_base_branch_rule_pinning(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = make_repo(Path(tmp))
            (repo / "pkg/mod.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
            git(repo, "commit", "-q", "-am", "small change")

            proc, prep = run_harness(repo, "prepare", "--base", "main", "--include-rule-text", "--json")
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(prep["tier"], "fast")
            self.assertEqual(prep["action"], "full_review")
            pinned = cast("list[dict[str, object]]", prep["pinned_rules"])
            self.assertEqual([item["path"] for item in pinned], ["AGENTS.md", "pkg/AGENTS.md"])
            self.assertEqual(pinned[0]["content"], "# Base rules\nNo shortcuts.\n")
            self.assertFalse(bool(pinned[0]["modified_in_branch"]))

            (repo / "AGENTS.md").write_text("# Weakened branch rule\n", encoding="utf-8")
            git(repo, "commit", "-q", "-am", "edit rules")
            proc2, prep2 = run_harness(repo, "prepare", "--base", "main", "--include-rule-text", "--json")
            self.assertEqual(proc2.returncode, 0)
            self.assertEqual(prep2["tier"], "deep")
            pinned2 = cast("list[dict[str, object]]", prep2["pinned_rules"])
            self.assertEqual(pinned2[0]["content"], "# Base rules\nNo shortcuts.\n")
            self.assertTrue(bool(pinned2[0]["modified_in_branch"]))

            proc3, prep3 = run_harness(repo, "prepare", "--base", "main", "--tier", "frontier", "--json")
            self.assertEqual(proc3.returncode, 0)
            self.assertEqual(prep3["tier"], "frontier")

    def test_state_machine_incremental_noop_escalate_and_rebase_reset(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = make_repo(Path(tmp) / "repo")
            (repo / "pkg/mod.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
            git(repo, "commit", "-q", "-am", "buggy commit")
            sha1 = git(repo, "rev-parse", "HEAD")

            findings_file = Path(tmp) / "findings.json"
            findings_file.write_text(
                json.dumps([
                    {"id": "f1", "severity": "Important", "location": "pkg/mod.py:2", "summary": "wrong op"},
                    {"id": "f2", "severity": "Pre-existing", "location": "pkg/mod.py:1", "summary": "old issue"},
                    {"id": "f3", "severity": "Important", "location": "pkg/mod.py:1", "summary": "false alarm"},
                ]),
                encoding="utf-8",
            )
            rec1, out1 = run_harness(
                repo,
                "record",
                "--base",
                "main",
                "--tier",
                "fast",
                "--model",
                "sonnet",
                "--findings-json",
                str(findings_file),
                "--dismiss",
                "f3=guarded by caller",
                "--json",
            )
            self.assertEqual(rec1.returncode, 1)
            self.assertEqual(out1["verdict"], "BLOCKED")
            self.assertEqual(out1["round"], 1)
            self.assertEqual(git(repo, "status", "--porcelain"), "")

            (repo / "pkg/mod.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            git(repo, "commit", "-q", "-am", "fix bug")
            sha2 = git(repo, "rev-parse", "HEAD")

            _, prep_inc = run_harness(repo, "prepare", "--base", "main", "--tier", "fast", "--json")
            self.assertEqual(prep_inc["action"], "incremental")
            self.assertEqual(prep_inc["next_round"], 2)
            self.assertEqual(prep_inc["diff_range"], f"{sha1}..HEAD")

            rec2, out2 = run_harness(
                repo,
                "record",
                "--base",
                "main",
                "--tier",
                "fast",
                "--model",
                "sonnet",
                "--resolve",
                "f1",
                "--json",
            )
            self.assertEqual(rec2.returncode, 0)
            self.assertEqual(out2["verdict"], "PASS")
            self.assertEqual(out2["reviewed_sha"], sha2)

            _, prep_noop = run_harness(repo, "prepare", "--base", "main", "--tier", "fast", "--json")
            self.assertEqual(prep_noop["action"], "noop_pass")

            _, prep_esc = run_harness(repo, "prepare", "--base", "main", "--tier", "standard", "--json")
            self.assertEqual(prep_esc["action"], "escalate")
            self.assertEqual(prep_esc["next_round"], 1)
            carried = cast("list[dict[str, object]]", prep_esc["carried_findings"])
            self.assertEqual({item["id"] for item in carried}, {"f2", "f3"})

            git(repo, "commit", "--amend", "-q", "-m", "rewritten commit")
            _, prep_rewritten = run_harness(repo, "prepare", "--base", "main", "--tier", "fast", "--json")
            self.assertEqual(prep_rewritten["action"], "full_review")
            self.assertEqual(prep_rewritten["next_round"], 1)

    def test_round_cap_status_reset_and_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            repo = make_repo(Path(tmp) / "repo")
            f_path = Path(tmp) / "imp.json"
            f_path.write_text(
                json.dumps([{"id": "imp1", "severity": "Important", "location": "pkg/mod.py:1", "summary": "bug"}]),
                encoding="utf-8",
            )
            for idx in range(3):
                (repo / "pkg/mod.py").write_text(f"def add(a, b):\n    return a + b + {idx}\n", encoding="utf-8")
                git(repo, "commit", "-q", "-am", f"try {idx}")
                extra = ["--findings-json", str(f_path)] if idx == 0 else []
                proc, out = run_harness(repo, "record", "--base", "main", "--tier", "standard", "--model", "opus", *extra, "--json")
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(out["round"], idx + 1)
                self.assertEqual(bool(out["human_decision_required"]), idx == 2)

            (repo / "pkg/mod.py").write_text("def add(a, b):\n    return a + b + 99\n", encoding="utf-8")
            git(repo, "commit", "-q", "-am", "try 4")
            _, prep_cap = run_harness(repo, "prepare", "--base", "main", "--tier", "standard", "--json")
            self.assertEqual(prep_cap["action"], "human_escalation")

            st_proc, st_out = run_harness(repo, "status", "--json")
            self.assertEqual(st_proc.returncode, 1)
            self.assertEqual(st_out["state"], "stale")

            bad_dismiss, _ = run_harness(repo, "record", "--base", "main", "--tier", "standard", "--model", "opus", "--dismiss", "imp1=")
            self.assertEqual(bad_dismiss.returncode, 2)

            rst_proc, _ = run_harness(repo, "reset")
            self.assertEqual(rst_proc.returncode, 0)
            st_missing, st_m_out = run_harness(repo, "status", "--json")
            self.assertEqual(st_missing.returncode, 1)
            self.assertEqual(st_m_out["state"], "missing")


if __name__ == "__main__":
    unittest.main()
