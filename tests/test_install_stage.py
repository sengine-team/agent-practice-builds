from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

if __package__:
    from .install_fixture import INSTALL, PLUGIN, PLUGIN_ID, InstallFixture
else:
    from install_fixture import INSTALL, PLUGIN, PLUGIN_ID, InstallFixture


class InstallStageTests(InstallFixture):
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
