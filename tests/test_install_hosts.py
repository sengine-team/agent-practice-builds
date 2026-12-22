from __future__ import annotations

import json
import unittest
from pathlib import Path

if __package__:
    from .install_fixture import MARKETPLACE, PLUGIN_ID, InstallFixture
else:
    from install_fixture import MARKETPLACE, PLUGIN_ID, InstallFixture


class InstallHostTests(InstallFixture):
    def test_missing_trust_helper_warns_once(self) -> None:
        (self.bin / "agent-ops").unlink()
        result = self.install("--host", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("warning: agent-ops trust-codex-hooks", result.stderr)

    def test_auto_skips_missing_hosts(self) -> None:
        (self.bin / "grok").unlink()
        (self.bin / "agy").unlink()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skipping grok", result.stdout)
        self.assertIn("Skipping agy", result.stdout)
        self.assertFalse(self.host_calls("grok"))
        self.assertFalse(self.host_calls("agy"))

    def test_auto_without_hosts_fails_before_dry_run_or_staging(self) -> None:
        for host in ("claude", "codex", "grok", "agy"):
            (self.bin / host).unlink()
        for options in ((), ("--dry-run",)):
            with self.subTest(options=options):
                result = self.install(*options)
                self.assertEqual(result.returncode, 1)
                self.assertIn("No host CLI found", result.stderr)
                self.assert_no_writes()

    def test_all_fails_before_writing_when_a_host_is_missing(self) -> None:
        (self.bin / "agy").unlink()
        result = self.install("--host", "all")
        self.assertEqual(result.returncode, 1)
        self.assertIn("agy", result.stderr)
        self.assert_no_writes()

    def test_invalid_argument_and_deprecated_positional_host(self) -> None:
        invalid = self.install("--unknown")
        self.assertEqual(invalid.returncode, 2)
        self.assert_no_writes()
        positional = self.install("codex")
        self.assertEqual(positional.returncode, 0, positional.stderr)
        self.assertIn("deprecated", positional.stderr)
        self.assertTrue(self.host_calls("codex"))
        self.assertTrue(self.host_calls("agent-ops"))
        for host in ("claude", "grok", "agy"):
            self.assertFalse(self.host_calls(host), host)

    def test_codex_trust_failure_is_an_install_failure(self) -> None:
        state = self.state()
        state["trust_status"] = 7
        self.state_path.write_text(json.dumps(state))
        result = self.install("--host", "codex")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Codex hook trust failed", result.stderr)

    def test_codex_path_change_replaces_registration_and_warns_for_old_agent_ops(
        self,
    ) -> None:
        state = self.state()
        state["trust_supported"] = False
        state["codex_marketplaces"] = [{"name": MARKETPLACE, "root": "/old/checkout"}]
        state["codex_plugins"] = [{"pluginId": PLUGIN_ID}]
        self.state_path.write_text(json.dumps(state))
        result = self.install("--host", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("warning: agent-ops trust-codex-hooks", result.stderr)
        calls = self.host_calls("codex")
        self.assertIn(["codex", "plugin", "remove", PLUGIN_ID], calls)
        self.assertIn(["codex", "plugin", "marketplace", "remove", MARKETPLACE], calls)
        self.assertGreaterEqual(calls.count(["codex", "plugin", "list", "--json"]), 2)
        added = [call[4] for call in calls if call[:4] == ["codex", "plugin", "marketplace", "add"]]
        self.assertEqual(added, [self.state()["codex_marketplaces"][0]["root"]])
        self.assertNotEqual(added[0], "/old/checkout")
        self.assertTrue((Path(added[0]) / "BUILD").is_file())


if __name__ == "__main__":
    unittest.main()
