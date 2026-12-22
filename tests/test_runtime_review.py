from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import override

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "plugin/skills/local-code-review/scripts/runtime_review.py"
)
REVISION = "a" * 40
WEB_ARTIFACTS = (
    "journey.txt",
    "outcome.txt",
    "runtime.log",
    "console.log",
    "network.log",
    "start.png",
    "result.png",
)


class RuntimeReviewTest(unittest.TestCase):
    root: Path

    @override
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("scope.json", json.dumps({"target": REVISION}))

    def git(self, *args: str) -> str:
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=Tests",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                "-C",
                str(self.root),
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, name: str, value: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-qm", "test fixture")
        return self.git("rev-parse", "HEAD")

    def cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=self.root,
            check=False,
            capture_output=True,
            text=True,
        )

    def test_scope_selects_shared_changes_and_skips_unchanged_and_worktree(
        self,
    ) -> None:
        self.git("init", "-q")
        self.write(
            "docs/features/menu.md",
            "---\nkind: feature\nsurfaces: [desktop, web]\nsource_paths:\n  - shared/**\n---\n",
        )
        self.write(
            "docs/features/search.md",
            "---\nkind: feature\nsurfaces: [cli]\nsource_paths: [cli/**]\n---\n",
        )
        self.write("shared/subdir/view.py", "original\n")
        self.write("cli/search.py", "original\n")
        base = self.commit()
        self.write("shared/subdir/view.py", "modified\n")
        self.write("other path\twith a tab.txt", "needs triage\n")
        target = self.commit()
        self.write("cli/search.py", "uncommitted\n")

        result = self.cli("scope", "--base", base)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "merge_base": base,
                "target": target,
                "changed_surfaces": [
                    {
                        "feature": "docs/features/menu.md",
                        "surface": surface,
                        "paths": ["shared/subdir/view.py"],
                    }
                    for surface in ("desktop", "web")
                ],
                "unmapped_paths": ["other path\twith a tab.txt"],
            },
        )

    def test_scope_keeps_deleted_feature_and_maps_added_doc(self) -> None:
        self.git("init", "-q")
        self.write(
            "docs/features/old.md",
            "---\nkind: feature\nsurfaces: [tui]\nsource_paths: [old.py]\n---\n",
        )
        self.write("old.py", "old\n")
        base = self.commit()
        self.git("mv", "old.py", "new.py")
        self.git("rm", "docs/features/old.md")
        self.write("docs/features/new.md", "---\nkind: feature\nsurfaces: [mcp]\n---\n")
        self.commit()

        result = self.cli("scope", "--base", base, "--target", "HEAD")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout)["changed_surfaces"],
            [
                {
                    "feature": "docs/features/new.md",
                    "surface": "mcp",
                    "paths": ["docs/features/new.md"],
                },
                {
                    "feature": "docs/features/old.md",
                    "surface": "tui",
                    "paths": ["docs/features/old.md", "old.py"],
                },
            ],
        )
        self.assertEqual(json.loads(result.stdout)["unmapped_paths"], ["new.py"])

    def test_bad_ref_or_malformed_mapping_fails(self) -> None:
        self.git("init", "-q")
        self.write("README.md", "base")
        base = self.commit()
        self.write(
            "docs/features/ui.md",
            "---\nkind: feature\nsurfaces: [web]\nsource_paths: web/**\n---\n",
        )
        self.commit()
        self.assertEqual(self.cli("scope", "--base", "missing-ref").returncode, 2)
        result = self.cli("scope", "--base", base)
        self.assertEqual(result.returncode, 2)
        self.assertIn("source_paths must be a list", result.stderr)

    def write_health(self, directory: Path, name: str, **overrides: object) -> None:
        health: dict[str, object] = {
            "revision": REVISION,
            "surface": name,
            "uncaught_errors": 0,
            "crashes": 0,
            "unexpected_exits": 0,
        }
        if name == "web":
            health.update(console_errors=0, network_errors=0)
        health.update(overrides)
        (directory / "health.json").write_text(json.dumps(health), encoding="utf-8")

    def web_bundle(self, **health: object) -> None:
        for name in WEB_ARTIFACTS:
            if name.endswith(".png"):
                (self.root / name).write_bytes(b"\x89PNG\r\n\x1a\nfixture")
            else:
                self.write(name, "captured\n")
        self.write_health(self.root, "web", **health)

    def verify_web(self) -> subprocess.CompletedProcess[str]:
        return self.cli("verify", ".", "--surface", "web", "--scope", "scope.json")

    def test_complete_clean_bundle_is_ready(self) -> None:
        self.git("init", "-q")
        sha = self.commit()
        review_scope = self.cli("scope", "--base", sha)
        self.assertEqual(review_scope.returncode, 0, review_scope.stderr)
        self.write("scope.json", review_scope.stdout)
        self.web_bundle(revision=sha)
        result = self.verify_web()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"Evidence ready for expert review: web {sha}", result.stdout)

    def test_revision_requires_full_sha(self) -> None:
        self.web_bundle(revision="HEAD")
        self.write("scope.json", json.dumps({"target": "HEAD"}))
        result = self.verify_web()
        self.assertEqual(result.returncode, 2)
        self.assertIn("target must be a full Git SHA", result.stderr)

    def test_missing_empty_or_invalid_artifacts_block_review(self) -> None:
        self.web_bundle()
        (self.root / "result.png").unlink()
        self.write("start.png", "plain text\n")
        self.write("network.log", "  \n")
        result = self.verify_web()
        self.assertEqual(result.returncode, 1)
        self.assertIn("result.png", result.stderr)
        self.assertIn("start.png", result.stderr)
        self.assertIn("network.log", result.stderr)

    def test_nonzero_invalid_and_missing_health_fields_block_review(self) -> None:
        for field in (
            "uncaught_errors",
            "crashes",
            "unexpected_exits",
            "console_errors",
            "network_errors",
        ):
            with self.subTest(field=field):
                self.web_bundle(**{field: 1})
                result = self.verify_web()
                self.assertEqual(result.returncode, 1)
                self.assertIn(field, result.stderr)
        self.web_bundle(network_errors=False)
        self.assertIn("network_errors", self.verify_web().stderr)
        self.write("health.json", json.dumps({"revision": REVISION, "surface": "web"}))
        self.assertIn("uncaught_errors", self.verify_web().stderr)

    def test_stale_health_or_visible_crash_blocks_review(self) -> None:
        self.web_bundle(revision="b" * 40)
        self.assertIn("revision or surface", self.verify_web().stderr)
        self.web_bundle()
        self.write("runtime.log", "starting\nTraceback (most recent call last):\n")
        result = self.verify_web()
        self.assertEqual(result.returncode, 1)
        self.assertIn("runtime.log: uncaught error or crash marker", result.stderr)

    def test_cli_requires_help_error_and_sibling_transcripts(self) -> None:
        self.write("journey.txt", "fixture\n")
        self.write("outcome.txt", "result\n")
        self.write("runtime.log", "expected exit 0\n")
        self.write("commands.txt", "stdout: saved; stderr: empty; exit: 0\n")
        self.write_health(self.root, "cli")
        args = ("verify", ".", "--surface", "cli", "--scope", "scope.json")
        result = self.cli(*args)
        self.assertEqual(result.returncode, 1)
        for name in ("help.txt", "error.txt", "sibling.txt"):
            self.assertIn(name, result.stderr)
            self.write(name, "captured\n")
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_each_interactive_surface_requires_its_own_artifacts(self) -> None:
        required = {
            "desktop": ("start.png", "result.png", "adjacent.png"),
            "tui": ("start.txt", "result.txt", "keys.txt"),
            "other": ("interaction.txt",),
            "mcp": (
                "requests.jsonl",
                "responses.jsonl",
                "discovery.txt",
                "error.txt",
                "sibling.txt",
            ),
        }
        for surface, paths in required.items():
            with self.subTest(surface=surface):
                bundle = self.root / surface
                bundle.mkdir()
                for name in ("journey.txt", "outcome.txt", "runtime.log"):
                    self.write(f"{surface}/{name}", "captured")
                self.write_health(bundle, surface)
                args = (
                    "verify",
                    str(bundle),
                    "--surface",
                    surface,
                    "--scope",
                    "scope.json",
                )
                result = self.cli(*args)
                self.assertEqual(result.returncode, 1)
                for name in paths:
                    self.assertIn(name, result.stderr)
                    body = (
                        b"\x89PNG\r\n\x1a\nfixture"
                        if name.endswith(".png")
                        else b"captured"
                    )
                    (bundle / name).write_bytes(body)
                result = self.cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
