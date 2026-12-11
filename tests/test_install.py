from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Literal, TypedDict, cast, override

INSTALL = Path(__file__).resolve().parents[1] / "install.sh"
PLUGIN = "agent-practice-builds"
MARKETPLACE = f"{PLUGIN}-local"
PLUGIN_ID = f"{PLUGIN}@{MARKETPLACE}"


class HostState(TypedDict):
    calls: list[list[str]]
    trust_status: int
    trust_supported: bool
    claude_marketplaces: list[dict[str, str]]
    claude_plugins: list[dict[str, str]]
    codex_marketplaces: list[dict[str, str]]
    codex_plugins: list[dict[str, str]]
    grok_plugins: list[dict[str, str]]
    agy_plugins: list[dict[str, str]]


HOST_STUB = r"""#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

path = Path(os.environ["INSTALL_TEST_STATE"])
state = json.loads(path.read_text())
host = Path(sys.argv[0]).name
args = sys.argv[1:]
PLUGIN = "agent-practice-builds"
MARKETPLACE = f"{PLUGIN}-local"
PLUGIN_ID = f"{PLUGIN}@{MARKETPLACE}"
state["calls"].append([host, *args])

def save(code=0):
    path.write_text(json.dumps(state))
    raise SystemExit(code)

def drop(items, name, key="name"):
    return [item for item in items if item.get(key) != name]

if host == "agent-ops":
    if args[-1:] == ["--help"]:
        if state["trust_supported"]:
            print("--plugin NAME")
        save()
    save(state["trust_status"])

if host == "claude":
    if args == ["plugin", "marketplace", "list", "--json"]:
        print(json.dumps(state["claude_marketplaces"]))
    elif args == ["plugin", "list", "--json"]:
        print(json.dumps(state["claude_plugins"]))
    elif args[:3] == ["plugin", "marketplace", "add"]:
        state["claude_marketplaces"] = drop(state["claude_marketplaces"], MARKETPLACE)
        state["claude_marketplaces"].append({"name": MARKETPLACE, "path": args[3]})
    elif args[:3] == ["plugin", "marketplace", "remove"]:
        state["claude_marketplaces"] = drop(state["claude_marketplaces"], args[3])
    elif args[:3] == ["plugin", "marketplace", "update"] or args[:2] == ["plugin", "update"]:
        pass
    elif args[:2] == ["plugin", "install"]:
        state["claude_plugins"] = drop(state["claude_plugins"], PLUGIN_ID, "id")
        state["claude_plugins"].append({"id": PLUGIN_ID})
    elif args[:2] == ["plugin", "uninstall"]:
        state["claude_plugins"] = drop(state["claude_plugins"], PLUGIN_ID, "id")
    else:
        save(1)
elif host == "codex":
    if args == ["plugin", "marketplace", "list", "--json"]:
        print(json.dumps({"marketplaces": state["codex_marketplaces"]}))
    elif args == ["plugin", "list", "--json"]:
        print(json.dumps({"installed": state["codex_plugins"]}))
    elif args[:3] == ["plugin", "marketplace", "add"]:
        state["codex_marketplaces"] = drop(state["codex_marketplaces"], MARKETPLACE)
        state["codex_marketplaces"].append({"name": MARKETPLACE, "root": args[3]})
    elif args[:3] == ["plugin", "marketplace", "remove"]:
        state["codex_marketplaces"] = drop(state["codex_marketplaces"], args[3])
    elif args[:2] == ["plugin", "add"]:
        state["codex_plugins"] = drop(state["codex_plugins"], PLUGIN_ID, "pluginId")
        state["codex_plugins"].append({"pluginId": PLUGIN_ID})
    elif args[:2] == ["plugin", "remove"]:
        state["codex_plugins"] = drop(state["codex_plugins"], PLUGIN_ID, "pluginId")
    else:
        save(1)
elif host == "grok":
    if args == ["plugin", "list", "--json"]:
        print(json.dumps(state["grok_plugins"]))
    elif args[:2] == ["plugin", "uninstall"]:
        key = args[-1]
        for index, item in enumerate(state["grok_plugins"]):
            if item.get("name") == key:
                del state["grok_plugins"][index]
                break
    elif args[:2] == ["plugin", "install"]:
        state["grok_plugins"].append({"name": PLUGIN, "repo_key": "new-builds"})
    else:
        save(1)
elif host == "agy":
    if args == ["plugin", "list", "--json"]:
        print(json.dumps(state["agy_plugins"]))
    elif args[:3] == ["plugin", "validate", "--strict"]:
        target = Path(args[3])
        valid = (target / ".antigravity-plugin" / "plugin.json").is_file()
        valid = valid and (target / "hooks.json").is_file()
        valid = valid and not (target / "hooks" / "hooks.json").exists()
        if not valid:
            save(1)
    elif args[:2] == ["plugin", "uninstall"]:
        state["agy_plugins"] = drop(state["agy_plugins"], args[-1])
    elif args[:2] == ["plugin", "install"]:
        state["agy_plugins"] = drop(state["agy_plugins"], PLUGIN)
        state["agy_plugins"].append({"name": PLUGIN})
    else:
        save(1)
else:
    save(1)
save()
"""


class InstallTests(unittest.TestCase):
    tempdir: tempfile.TemporaryDirectory[str]
    root: Path
    bin: Path
    state_path: Path

    @override
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.state_path = self.root / "state.json"
        self.state_path.write_text(
            json.dumps(
                {
                    "calls": [],
                    "trust_status": 0,
                    "trust_supported": True,
                    "claude_marketplaces": [],
                    "claude_plugins": [],
                    "codex_marketplaces": [],
                    "codex_plugins": [],
                    "grok_plugins": [],
                    "agy_plugins": [],
                }
            )
        )
        for name in ("claude", "codex", "grok", "agy", "agent-ops"):
            stub = self.bin / name
            stub.write_text(HOST_STUB)
            stub.chmod(0o755)
        for name in (
            "cp",
            "dirname",
            "env",
            "find",
            "flock",
            "git",
            "jq",
            "mkdir",
            "mktemp",
            "mv",
            "python3",
            "rm",
        ):
            source = shutil.which(name, path=os.defpath) or shutil.which(name)
            if source is None:
                self.fail(f"missing required test command: {name}")
            (self.bin / name).symlink_to(source)

    @override
    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def state(self) -> HostState:
        # The stubs exclusively write this object-shaped state file.
        return cast("HostState", json.loads(self.state_path.read_text()))

    def install(self, *args: str, script: Path = INSTALL) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(
            {
                "HOME": str(self.root / "home"),
                "XDG_DATA_HOME": str(self.root / "data"),
                "INSTALL_TEST_STATE": str(self.state_path),
                "PATH": str(self.bin),
            }
        )
        return subprocess.run(
            ["/bin/sh", str(script), *args],
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    def host_calls(self, host: str) -> list[list[str]]:
        return [call for call in self.state()["calls"] if call[0] == host]

    def named_count(
        self,
        state_key: Literal[
            "claude_plugins", "codex_plugins", "grok_plugins", "agy_plugins"
        ],
        entry_key: str,
        name: str,
    ) -> int:
        entries = self.state()[state_key]
        return sum(entry.get(entry_key) == name for entry in entries)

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
        second = self.install()
        self.assertEqual((first.returncode, second.returncode), (0, 0), second.stderr)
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

    def test_all_fails_before_writing_when_a_host_is_missing(self) -> None:
        (self.bin / "agy").unlink()
        result = self.install("--host", "all")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.host_calls("claude"))
        self.assertFalse((self.root / "data").exists())

    def test_dry_run_and_uninstall(self) -> None:
        result = self.install("--dry-run", "--host", "claude,codex,grok,agy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "data").exists())
        self.assertFalse(self.host_calls("claude"))
        self.assertEqual(self.install("--host", "all").returncode, 0)
        result = self.install("--uninstall", "--host", "all")
        self.assertEqual(result.returncode, 0, result.stderr)
        final_state = self.state()
        for key in ("claude_plugins", "codex_plugins", "grok_plugins", "agy_plugins"):
            self.assertFalse(final_state[key], key)

    def test_invalid_argument_and_deprecated_positional_host(self) -> None:
        invalid = self.install("--unknown")
        self.assertEqual(invalid.returncode, 2)
        positional = self.install("codex")
        self.assertEqual(positional.returncode, 0, positional.stderr)
        self.assertIn("deprecated", positional.stderr)

    def test_codex_trust_failure_is_an_install_failure(self) -> None:
        state = self.state()
        state["trust_status"] = 7
        self.state_path.write_text(json.dumps(state))
        result = self.install("--host", "codex")
        self.assertEqual(result.returncode, 1)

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


if __name__ == "__main__":
    unittest.main()
