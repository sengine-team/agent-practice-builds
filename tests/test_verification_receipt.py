from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Mapping

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verification_receipt.py"
PASS_THROUGH = '#!/bin/sh\nwhile [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n'
DOC = "---\nkind: feature\ninstall_kind: {kind}\nsource_paths:\n  - plugin/**\n  - systemd/user/*\n  - install.sh\n---\n\n# Bar\n"


class ReceiptCase(unittest.TestCase):
    root: Path
    env: dict[str, str]
    repo: Path
    shell: Path
    copy: Path
    scratch: Path
    shot: Path

    @override
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        tools = {"gui-sandbox": PASS_THROUGH, "systemd-run": PASS_THROUGH, "check-live-links": "#!/bin/sh\nexit 0\n",
                 "quickshell": "#!/bin/sh\nexit 0\n", "omarchy": "#!/bin/sh\nexit 0\n",
                 "systemctl": '#!/bin/sh\necho "Result=${UNIT_RESULT:-success}"\n'}
        for name, body in tools.items():
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755)
        ident = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_CONFIG_NOSYSTEM": "1"}
        self.env = {**os.environ, **ident, "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
                    "GIT_CONFIG_GLOBAL": os.devnull, "XDG_STATE_HOME": str(self.root / "state"),
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        self.repo = self.make_repo("quota", {"plugin/manifest.json": "{}", "plugin/Bar.qml": "Item {}\n",
                                             "install.sh": "#!/bin/sh\nexit 0\n", "docs/features/bar.md": DOC.format(kind="omarchy-plugin")})
        self.shell = self.make_repo("shell", {"shell.qml": "Item {}\n"})
        self.copy, self.scratch = self.root / "copy", self.root / "home"
        self.shot = self.root / "bar.png"
        self.shot.write_bytes(b"png")

    def git(self, repo: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def make_repo(self, name: str, files: dict[str, str]) -> Path:
        repo = self.root / name
        repo.mkdir()
        self.git(repo, "init", "-q")
        self.commit(repo, files)
        return repo

    def commit(self, repo: Path, files: dict[str, str]) -> str:
        for rel, body in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(body)
            (repo / rel).chmod(0o755)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "c")
        return self.git(repo, "rev-parse", "HEAD")

    def cli(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], cwd=cwd or self.repo, env=self.env,
                              capture_output=True, text=True, check=False)

    def receipt_path(self, surface: str = "bar", sha: str | None = None) -> Path:
        sha = sha or self.git(self.repo, "rev-parse", "HEAD")
        return self.root / "state" / "agent-practice" / "receipts" / "quota" / sha / f"sandbox-install--{surface}.json"

    def append(self, step: str, *argv: str, extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
        return self.cli("record", "--append", str(self.receipt_path()), "--step", step, *extra, "--", *argv)

    def plugin_flow(self) -> Path:
        first = self.cli("record", "--stage", "sandbox-install", "--surface", "bar", "--install-kind", "omarchy-plugin",
                         "--step", "install", "--runtime-source", str(self.shell), "--runtime-copy", str(self.copy),
                         "--", "gui-sandbox", "env-home", "sb1", str(self.scratch), "--", "./install.sh", "--bar-only")
        self.assertEqual(first.returncode, 0, first.stderr)
        for step, argv in (("link-check", ["check-live-links", "home", str(self.scratch), "--repo", "."]),
                           ("launch", ["gui-sandbox", "launch", "sb1", "--home", str(self.scratch), "--", "quickshell", "-n", "-p", str(self.copy)])):
            self.assertEqual(self.append(step, *argv).returncode, 0)
        self.assertEqual(self.append("validate", "omarchy", "plugin", "validate", extra=("--artifact", str(self.shot))).returncode, 0)
        return self.receipt_path()

    def edit_receipt(self, change: Mapping[str, object]) -> None:
        path = self.receipt_path()
        path.write_text(json.dumps({**json.loads(path.read_text()), **change}))

    def verify(self, base: str = "4b825dc642cb6eb9a060e54bf8d69288fbee4904") -> subprocess.CompletedProcess[str]:
        return self.cli("verify", "--repo", str(self.repo), "--sha", "HEAD", "--base", base)


class RecordTests(ReceiptCase):
    def test_record_writes_v1_receipt_with_hashed_artifacts(self) -> None:
        path = self.plugin_flow()
        receipt = json.loads(path.read_text())
        self.assertEqual(receipt["schema"], "verification-receipt/v1")
        self.assertEqual((receipt["repo"], receipt["sha"], receipt["tree_clean"]), ("quota", path.parent.name, True))
        self.assertEqual(receipt["runtime_source"]["sha"], self.git(self.shell, "rev-parse", "HEAD"))
        self.assertEqual((receipt["runtime_source"]["dirty"], receipt["runtime_source"]["copy"]), (False, str(self.copy)))
        self.assertEqual([c["step"] for c in receipt["commands"]], ["install", "link-check", "launch", "validate"])
        self.assertEqual((receipt["commands"][0]["cwd"], receipt["commands"][0]["exit"]), (".", 0))
        art = receipt["artifacts"][0]
        self.assertEqual((art["kind"], art["path"]), ("screenshot", "3-validate/bar.png"))
        self.assertEqual((path.parent / path.stem / art["path"]).read_bytes(), b"png")

    def test_failing_command_is_recorded_with_its_status(self) -> None:
        proc = self.cli("record", "--stage", "live-capture", "--surface", "bar", "--install-kind", "cli", "--step", "smoke",
                        "--capture-stdout", "--", "sh", "-c", "echo hi; exit 3")
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(proc.stdout, "hi\n")
        path = self.receipt_path().with_name("live-capture--bar.json")
        cmd = json.loads(path.read_text())["commands"][0]
        self.assertEqual((cmd["exit"], cmd["stdout"]), (3, "0-smoke/stdout.txt"))
        self.assertEqual((path.parent / path.stem / cmd["stdout"]).read_text(), "hi\n")

    def test_dirty_tree_and_tree_change_write_nothing(self) -> None:
        base = ("record", "--stage", "sandbox-install", "--surface", "bar", "--install-kind", "cli", "--step", "install", "--")
        (self.repo / "stray.txt").write_text("x")
        self.assertEqual(self.cli(*base, "true").returncode, 2)
        (self.repo / "stray.txt").unlink()
        proc = self.cli(*base, "sh", "-c", "echo x > stray.txt")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("receipt not written", proc.stderr)
        self.assertFalse(self.receipt_path().exists())

    def test_repo_is_main_worktree_name_and_plugin_needs_runtime_source(self) -> None:
        tree = self.root / "dispatch-x"
        self.git(self.repo, "worktree", "add", "-q", str(tree))
        proc = self.cli("record", "--stage", "live-install", "--surface", "bar", "--install-kind", "cli", "--step", "install",
                        "--", "true", cwd=tree)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.receipt_path().with_name("live-install--bar.json").is_file())
        missing = self.cli("record", "--stage", "sandbox-install", "--surface", "bar", "--install-kind", "omarchy-plugin",
                           "--step", "install", "--", "true")
        self.assertEqual(missing.returncode, 2)


class VerifyTests(ReceiptCase):
    def test_full_plugin_flow_passes(self) -> None:
        self.plugin_flow()
        proc = self.verify()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("ok: bar", proc.stdout)

    def test_missing_receipt_and_uncovered_path_fail(self) -> None:
        self.assertIn("missing: sandbox-install receipt for bar", self.verify().stdout)
        self.commit(self.repo, {"docs/features/bar.md": DOC.format(kind="omarchy-plugin").replace("  - install.sh\n", "")})
        self.plugin_flow()
        base = self.git(self.repo, "rev-parse", "HEAD")
        self.commit(self.repo, {"install.sh": "#!/bin/sh\necho v2\n"})
        proc = self.verify(base)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.strip(), "uncovered: install.sh")

    def test_untouched_surface_needs_no_receipt(self) -> None:
        base = self.git(self.repo, "rev-parse", "HEAD")
        self.commit(self.repo, {"README.md": "x\n"})
        self.assertEqual(self.verify(base).returncode, 0)

    def test_tampered_or_failed_receipts_are_rejected(self) -> None:
        path = self.plugin_flow()
        (path.parent / path.stem / "3-validate" / "bar.png").write_bytes(b"other")
        self.assertIn("does not match its sha256", self.verify().stdout)
        (path.parent / path.stem / "3-validate" / "bar.png").write_bytes(b"")
        self.assertIn("is empty", self.verify().stdout)
        self.plugin_flow()
        self.assertEqual(self.append("validate", "false").returncode, 1)
        self.assertIn("failed: step validate exited 1", self.verify().stdout)
        for change, text in (({"schema": "verification-receipt/v2"}, "unknown schema"), ({"repo": "other"}, "repo is 'other'")):
            self.plugin_flow()
            self.edit_receipt(change)
            self.assertIn(text, self.verify().stdout)

    def test_wrong_runtime_or_steps_are_rejected(self) -> None:
        self.plugin_flow()
        receipt = json.loads(self.receipt_path().read_text())
        receipt["commands"][0]["argv"] = ["./install.sh"]
        receipt["commands"][2]["argv"][-1] = "/elsewhere"
        receipt["commands"][1]["argv"][2] = "/home/user"
        receipt["commands"][3].update(step="extra", argv=["systemd-run", "--machine=tester@.host", "--user", "--pipe", "--wait", "--", "x"])
        self.edit_receipt(receipt)
        out = self.verify().stdout
        for text in ("install does not run under gui-sandbox env-home", "launch is not quickshell", "link-check is not",
                     "uses the container wrapper", "missing step: validate"):
            self.assertIn(text, out)

    def test_receipt_carries_to_later_commit_until_surface_changes(self) -> None:
        self.plugin_flow()
        self.commit(self.repo, {"docs/notes.md": "x\n"})
        proc = self.verify()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("carried to", proc.stdout)
        self.commit(self.repo, {"plugin/Bar.qml": "Item { id: v2 }\n"})
        self.assertIn("missing: sandbox-install receipt for bar", self.verify().stdout)

    def test_systemd_user_flow_needs_container_and_success(self) -> None:
        self.commit(self.repo, {"docs/features/bar.md": DOC.format(kind="systemd-user"), "systemd/user/q.service": "[Service]\n"})
        run = ["systemd-run", "--machine=tester@.host", "--user", "--pipe", "--wait", "--"]
        record = ("record", "--stage", "sandbox-install", "--surface", "bar", "--install-kind", "systemd-user", "--step", "install")
        self.assertEqual(self.cli(*record, "--", *run, "./install.sh").returncode, 0)
        self.append("link-check", *run, "check-live-links", "home", "/home/tester")
        self.append("unit-start", *run, "systemctl", "--user", "show", "-p", "Result", "q.service", extra=("--capture-stdout",))
        self.assertEqual(self.verify().returncode, 0, self.verify().stdout)
        self.env["UNIT_RESULT"] = "exit-code"
        self.append("unit-start", *run, "systemctl", "--user", "show", "-p", "Result", "q.service", extra=("--capture-stdout",))
        self.append("smoke", "true")
        out = self.verify().stdout
        self.assertIn("unit-start lacks a stdout artifact with Result=success", out)
        self.assertIn("step smoke does not run in the tester container", out)


class SurfacesAndUsageTests(ReceiptCase):
    def test_surfaces_exit_codes(self) -> None:
        proc = self.cli("surfaces", "--repo", str(self.repo))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("plugin/Bar.qml", proc.stdout.split())
        self.assertEqual(self.cli("surfaces", "--repo", str(self.shell)).returncode, 0)

    def test_usage_errors_exit_2(self) -> None:
        self.assertEqual(self.cli("verify", "--repo", str(self.repo), "--sha", "nope", "--base", "HEAD").returncode, 2)
        self.assertEqual(self.cli("verify", "--repo", str(self.repo)).returncode, 2)
        self.assertEqual(self.cli("record", "--step", "x").returncode, 2)


if __name__ == "__main__":
    unittest.main()
