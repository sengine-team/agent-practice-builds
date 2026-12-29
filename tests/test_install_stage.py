from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from .install_fixture import INSTALL, PLUGIN, PLUGIN_ID, InstallFixture
else:
    from install_fixture import INSTALL, PLUGIN, PLUGIN_ID, InstallFixture


class InstallStageTests(InstallFixture):
    def test_installer_environment_overrides_inherited_paths(self) -> None:
        script = self.root / "check-environment"
        keys = ("HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "UV_CACHE_DIR")
        script.write_text('printf "%s\\n" ' + " ".join(f'"${{{key}}}"' for key in keys) + "\n")
        with patch.dict(os.environ, dict.fromkeys(keys, "/outside-scratch")):
            result = self.install(script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [str(self.root / name) for name in (
            "home", "data", "runtime", "uv-tools", "uv-bin", "uv-cache",
        )])

    def test_guard_detects_forbidden_calls_even_when_installer_ignores_failure(self) -> None:
        script = self.root / "try-host-commands"
        script.write_text("uv --help || :\nsystemctl --user --help || :\nquickshell --help || :\n")
        with self.assertRaisesRegex(AssertionError, r"uv\nsystemctl\nquickshell"):
            self.install(script=script)

    def test_both_installers_replace_helper_links_with_copies(self) -> None:
        (dest := self.root / "home/.local/bin").mkdir(parents=True)
        scripts = INSTALL.parent / "scripts"
        sources = [scripts / name for name in ("verification-receipt", "verification_receipt.py", "check-live-links", "check_live_links.py", "clean-scratch", "clean_scratch.py", "wait-for-cpu")]
        package = sorted((scripts / "practice_builds").rglob("*.py"))
        sentinel, missing = self.root / "sentinel", self.root / "missing"
        sentinel.write_bytes(b"preserve this target")
        for command in (["./install.sh", "--host", "none"], ["just", "install-cpu-gate"]):
            for target in (sentinel, missing):
                for source in sources:
                    (dest / source.name).unlink(missing_ok=True)
                    (dest / source.name).symlink_to(target)
                result = self.run_installer(command)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(sentinel.read_bytes(), b"preserve this target")
                self.assertFalse(missing.exists())
                for source in sources:
                    artifact = dest / source.name
                    self.assertFalse(artifact.is_symlink(), source.name)
                    self.assertEqual(artifact.read_bytes(), source.read_bytes())
                self.assertEqual([(dest / module.relative_to(scripts)).read_bytes() for module in package], [module.read_bytes() for module in package])
                help_result = subprocess.run([str(dest / "clean-scratch"), "--help"], cwd=self.root, capture_output=True, text=True, check=False)
                self.assertIn("Usage: clean-scratch", help_result.stdout, help_result.stderr)

    def test_dropped_helpers_go_only_when_their_content_is_known(self) -> None:
        shutil.copytree(INSTALL.parent / "scripts", scripts := self.root / "scripts")
        known = b"print('installed by an earlier version')\n"
        names = ("heavy_lane.py", "clean_scratch_cli.py", "clean_scratch_tmp.py", "clean_scratch_mounts.py")
        with (scripts / "dropped-helpers.sha256").open("a", encoding="utf-8") as listed:
            listed.writelines(f"{hashlib.sha256(known).hexdigest()}  {name}\n" for name in names)
        (dest := self.root / "bin with space").mkdir()
        removed, edited, linked, folder = (dest / name for name in names)
        removed.write_bytes(known)
        edited.write_bytes(known + b"# mine\n")
        (own := self.root / "own.py").write_bytes(known)
        linked.symlink_to(own)
        folder.mkdir()
        (stranger := dest / "clean_scratch_extra.py").write_bytes(known)
        result = subprocess.run(["sh", str(scripts / "install-helper-package"), "--remove-dropped", str(dest)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(removed.exists())
        self.assertEqual((edited.read_bytes(), linked.is_symlink(), own.read_bytes(), folder.is_dir(), stranger.read_bytes()), (known + b"# mine\n", True, known, True, known))
        for kept in (edited, linked, folder):
            self.assertEqual(result.stderr.count(f"left in place: {kept}"), 1, result.stderr)
        self.assertNotIn(str(stranger), result.stderr)

    def test_both_installers_check_for_dropped_helpers(self) -> None:
        (dest := self.root / "home/.local/bin").mkdir(parents=True)
        (kept := dest / "heavy_lane.py").write_text("not from this package\n")
        for command in (["./install.sh", "--host", "none"], ["just", "install-cpu-gate"]):
            result = self.run_installer(command)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"left in place: {kept}", result.stderr)
            self.assertEqual(kept.read_text(), "not from this package\n")

    def test_none_stages_without_host_registration(self) -> None:
        result = self.install("--host", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        versions = self.root / "data" / "agent-practices" / PLUGIN / "versions"
        self.assertEqual(len(list(versions.glob("*/BUILD"))), 1)
        for host in ("claude", "codex", "grok", "agy"):
            self.assertFalse(self.host_calls(host), host)

    def test_auto_installs_and_repeat_is_idempotent(self) -> None:
        state = self.state()
        state["grok_plugins"] = [
            {"name": PLUGIN, "repo_key": "old-one"},
            {"name": PLUGIN, "repo_key": "old-two"},
            {"name": "foreign", "repo_key": "foreign"},
        ]
        self.state_path.write_text(json.dumps(state))
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stderr)
        installed = self.state()
        claude_path = installed["claude_marketplaces"][0]["path"]
        codex_root = installed["codex_marketplaces"][0]["root"]
        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        versions = self.root / "data" / "agent-practices" / PLUGIN / "versions"
        self.assertEqual(len(list(versions.glob("*/BUILD"))), 1)
        repeated = self.state()
        self.assertEqual(repeated["claude_marketplaces"][0]["path"], claude_path)
        self.assertEqual(repeated["codex_marketplaces"][0]["root"], codex_root)
        self.assertEqual(self.named_count("claude_plugins", "id", PLUGIN_ID), 1)
        self.assertEqual(self.named_count("codex_plugins", "pluginId", PLUGIN_ID), 1)
        self.assertEqual(self.named_count("grok_plugins", "name", PLUGIN), 1)
        self.assertEqual(self.named_count("grok_plugins", "name", "foreign"), 1)
        removals = [
            call
            for call in self.host_calls("grok")
            if call[1:3] == ["plugin", "uninstall"]
        ]
        self.assertGreaterEqual(len(removals), 3)
        self.assertEqual(self.named_count("agy_plugins", "name", PLUGIN), 1)
        self.assertIn(
            ["agent-ops", "trust-codex-hooks", "--plugin", PLUGIN_ID],
            self.host_calls("agent-ops"),
        )
        validated = [
            call
            for call in self.host_calls("agy")
            if call[1:4] == ["plugin", "validate", "--strict"]
        ]
        self.assertEqual(len(validated), 2)

    def test_changed_checkout_publishes_new_version_and_preserves_old_hooks(self) -> None:
        first = self.install("--host", "all")
        self.assertEqual(first.returncode, 0, first.stderr)
        original = Path(self.state()["codex_marketplaces"][0]["root"])
        checkout = self.root / "second checkout"
        checkout.mkdir()
        for directory in (".agents/plugins", ".claude-plugin", "plugin"):
            shutil.copytree(INSTALL.parent / directory, checkout / directory)
        script = checkout / "install.sh"
        shutil.copy2(INSTALL, script)
        unchanged = self.install("--host", "codex", script=script)
        self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
        self.assertEqual(self.state()["codex_marketplaces"][0]["root"], str(original))
        notice = checkout / "plugin/NOTICE"
        notice.write_text("Updated fixture notice")
        second = self.install("--host", "all", script=script)
        self.assertEqual(second.returncode, 0, second.stderr)
        state = self.state()
        updated = Path(state["codex_marketplaces"][0]["root"])
        self.assertNotEqual(original, updated)
        self.assertEqual(state["claude_marketplaces"][0]["path"], str(updated))
        self.assertEqual((updated / "plugin/NOTICE").read_text(), notice.read_text())
        self.assertTrue((original / "plugin/hooks/remind.py").is_file())
        self.assertIn(["grok", "plugin", "install", str(updated / "plugin"), "--trust"], self.host_calls("grok"))

    def test_dry_run_and_uninstall(self) -> None:
        result = self.install("--dry-run", "--host", "claude,codex,grok,agy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_no_writes()
        for command in (
            "claude plugin marketplace add",
            "claude plugin install",
            "codex plugin marketplace add",
            "codex plugin add",
            "agent-ops trust-codex-hooks --plugin",
            "grok plugin install",
            "agy plugin validate --strict",
            "agy plugin install",
        ):
            self.assertIn(command, result.stdout)
        installed = self.install("--host", "all")
        self.assertEqual(installed.returncode, 0, installed.stderr)
        version = Path(self.state()["codex_marketplaces"][0]["root"])
        result = self.install("--uninstall", "--host", "all")
        self.assertEqual(result.returncode, 0, result.stderr)
        final_state = self.state()
        for key in (
            "claude_plugins",
            "codex_plugins",
            "grok_plugins",
            "agy_plugins",
            "claude_marketplaces",
            "codex_marketplaces",
        ):
            self.assertFalse(final_state[key], key)
        self.assertTrue((version / "BUILD").is_file())


if __name__ == "__main__":
    unittest.main()
