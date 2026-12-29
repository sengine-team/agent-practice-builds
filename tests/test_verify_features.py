from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts/verify_features.py"


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=cwd or REPO_ROOT,
        capture_output=True,
        text=True,
    )


def write_doc(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class VerifyFeaturesTests(unittest.TestCase):
    def test_a_copy_runs_without_the_plugin_and_refuses_a_sidecar(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            shutil.copy(SCRIPT, root / "scripts")
            shutil.copytree(SCRIPT.parent / "feature_proofs", root / "scripts/feature_proofs", ignore=shutil.ignore_patterns("__pycache__"))
            write_doc(root, "docs/features/a.md", "---\nkind: feature\n---\n- `feat.a` (`cli`) A.\n\n```sh verify feat.a\ntrue\n```\n")
            command = [sys.executable, "-B", "scripts/verify_features.py", "--strict-coverage"]
            env = {key: value for key, value in os.environ.items() if key != "AGENT_PRACTICE_SIDECAR"}
            plain = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, check=False)
            self.assertEqual(plain.returncode, 0, plain.stderr)
            self.assertIn("feat.a", plain.stdout)
            home, side = root / "home", root / "side"
            side.mkdir()
            env |= {"HOME": str(home), "XDG_CONFIG_HOME": str(home), "XDG_STATE_HOME": str(home / "state"), "GIT_CEILING_DIRECTORIES": str(root.parent)}
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            config, pointer = home / "agent-ops/config.toml", root / ".git/info/agent-practice-sidecar"
            for label, files, args, extra in (
                ("--sidecar", {}, ["--sidecar", "side"], {}),
                ("AGENT_PRACTICE_SIDECAR", {}, [], {"AGENT_PRACTICE_SIDECAR": "side"}),
                (str(pointer), {pointer: f"# note\n{side}\n"}, [], {}),
                ("sidecar.toml", {root / "sidecar.toml": 'app_root = "."\n'}, ["--repo-root", "docs"], {}),
                (str(config), {config: f'[sidecars.x]\nrepo = "{root}"\ndir = "{side}"\n'}, [], {}),
            ):
                with self.subTest(label=label):
                    for path, text in files.items():
                        write_doc(path.parent, path.name, text)
                    refused = subprocess.run([*command, *args], cwd=root, env=env | extra, capture_output=True, text=True, check=False)
                    self.assertEqual((refused.returncode, refused.stdout), (2, ""), refused.stderr)
                    self.assertIn(label, refused.stderr)
                    self.assertIn("needs plugin/hooks/builds_sidecar.py", refused.stderr)
                    for path in files:
                        path.unlink()
            for unrelated in (f'[sidecars.x]\nrepo = "/usr"\ndir = "{side}"\n', f'[sidecars.x]\nrepo = "{root}"\n', "[other]\n", "broken ["):
                with self.subTest(unrelated=unrelated):
                    write_doc(config.parent, config.name, unrelated)
                    self.assertEqual(subprocess.run(command, cwd=root, env=env, check=False, capture_output=True).returncode, 0)

    def test_automated_proofs_run_isolated_and_manual_blocks_never_execute(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            marker = root / "must-not-exist"
            write_doc(root, "docs/features/README.md", "---\nkind: process\n---\n# Index\n")
            write_doc(
                root,
                "docs/features/sample.md",
                "---\nkind: feature\n---\n# Sample\n\n## Sub-features\n\n"
                "- `feat.alpha` (`cli`) First check.\n"
                "- `feat.beta` (`cli`) Second check.\n"
                "- `feat.manual-ui` (`human` / `ui`) Visual check.\n"
                "- `feat.llm-judge` (`llm` / `skill`) Quality check.\n\n"
                "## Driving it\n\n"
                "```sh verify feat.alpha\n"
                'test -d "$REPO_ROOT"\n'
                'test "$(pwd -P)" = "$SCRATCH_DIR"\n'
                'test -d "$EVIDENCE_DIR"\n'
                'test -d "$TMPDIR"\n'
                "printf 'alpha-ok' > local-only.txt\n"
                "```\n\n"
                "<!-- verify: feat.beta -->\n"
                "```bash\n"
                "test ! -e local-only.txt\n"
                'test "$FEATURE_IDS" = "feat.beta"\n'
                "```\n\n"
                '```sh manual feat.manual-ui requires display\ntouch "$REPO_ROOT/must-not-exist"\nexit 99\n```\n\n'
                "<!-- judgment: feat.llm-judge evaluate phrasing with live model -->\n",
            )
            proc = run_cli("--repo-root", str(root), "--json", "--strict-coverage")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = cast("dict[str, object]", json.loads(proc.stdout))
            self.assertFalse(marker.exists())
            self.assertEqual(
                data["features"],
                {"feat.alpha": "pass", "feat.beta": "pass", "feat.manual-ui": "manual", "feat.llm-judge": "judgment"},
            )
            self.assertEqual(
                data["summary"],
                {"passed": 2, "failed": 0, "listed": 0, "manual_judgment": 2, "uncovered": 0, "errors": 0},
            )
            auto_entries = cast("list[dict[str, object]]", data["automated"])
            self.assertEqual(len(auto_entries), 2)
            self.assertIsNone(auto_entries[0]["scratch_dir"])

    def test_failure_timeout_and_keep_scratch(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            write_doc(
                root,
                "docs/features/fail.md",
                "---\nkind: feature\n---\n# Fail\n\n## Sub-features\n\n"
                "- `feat.boom` (`cli`) Fails.\n"
                "- `feat.hang` (`cli`) Times out.\n\n"
                "## Driving it\n\n"
                "```sh verify feat.boom\necho 'broken output' >&2\nexit 7\n```\n\n"
                "```sh verify feat.hang\nwhile true; do :; done\n```\n",
            )
            scratch_root = root / "custom-scratch"
            proc = run_cli("--repo-root", str(root), "--scratch-root", str(scratch_root), "--timeout", "0.2", "--keep-scratch", "--json")
            self.assertEqual(proc.returncode, 1)
            data = cast("dict[str, object]", json.loads(proc.stdout))
            self.assertEqual(data["features"], {"feat.boom": "fail", "feat.hang": "fail"})
            auto_entries = cast("list[dict[str, object]]", data["automated"])
            self.assertEqual([e["returncode"] for e in auto_entries], [7, 124])
            self.assertIn("broken output", str(auto_entries[0]["stderr"]))
            self.assertIn("timed out", str(auto_entries[1]["stderr"]))
            for entry in auto_entries:
                scratch = Path(str(entry["scratch_dir"]))
                self.assertTrue(scratch.is_dir())
                self.assertEqual(scratch.parent, scratch_root)

    def test_validation_errors_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            write_doc(
                root,
                "docs/features/bad.md",
                "---\nkind: feature\n---\n# Bad\n\n## Sub-features\n\n"
                "- `feat.known` (`cli`) Known.\n\n"
                "## Driving it\n\n"
                "```python verify feat.known\nprint('not shell')\n```\n\n"
                "```sh verify feat.typo\necho ok\n```\n\n"
                "<!-- verify: feat.known -->\n"
                "Plain paragraph breaks dangling verify comment.\n",
            )
            proc = run_cli("--repo-root", str(root), "--list")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("must use sh or bash", proc.stdout)
            self.assertIn("unknown feature id 'feat.typo'", proc.stdout)
            self.assertIn("verify comment must be followed by a fenced shell block", proc.stdout)

    def test_list_filter_strict_coverage_and_cli_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proof root ", dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            ran = root / "ran-flag"
            write_doc(
                root,
                "docs/features/filter.md",
                "---\nkind: feature\n---\n# Filter\n\n## Sub-features\n\n"
                "- `feat.one` (`cli`) One.\n"
                "- `feat.two` (`cli`) Two.\n\n"
                "## Driving it\n\n"
                '```sh verify feat.one\ntouch "$REPO_ROOT/ran-flag"\n```\n',
            )
            listed = run_cli("--repo-root", str(root), "--list", "--json")
            self.assertEqual(listed.returncode, 0)
            self.assertFalse(ran.exists())
            listed_data = cast("dict[str, object]", json.loads(listed.stdout))
            self.assertEqual(listed_data["features"], {"feat.one": "listed", "feat.two": "uncovered"})

            strict_fail = run_cli("--repo-root", str(root), "--list", "--strict-coverage")
            self.assertEqual(strict_fail.returncode, 1)
            self.assertIn("[UNCOVERED] feat.two", strict_fail.stdout)

            filtered = run_cli("--repo-root", str(root), "--feature", "feat.one", "--strict-coverage")
            self.assertEqual(filtered.returncode, 0, filtered.stdout + filtered.stderr)
            self.assertTrue(ran.exists())

            bad_feat = run_cli("--repo-root", str(root), "--feature", "feat.missing")
            self.assertEqual(bad_feat.returncode, 2)
            bad_path = run_cli("--repo-root", str(root), "docs/features/missing.md")
            self.assertEqual(bad_path.returncode, 2)
