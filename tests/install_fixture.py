from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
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


HOST_STUB = r"""import json
import os
import sys
from pathlib import Path

path = Path(os.environ["INSTALL_TEST_STATE"])
state = json.loads(path.read_text())
host = Path(sys.argv[1]).name
args = sys.argv[2:]
PLUGIN = "agent-practice-builds"
MARKETPLACE = f"{PLUGIN}-local"
state["calls"].append([host, *args])

def save(code=0):
    path.write_text(json.dumps(state))
    raise SystemExit(code)

def drop(items, name, key="name"):
    return [item for item in items if item.get(key) != name]

def chosen_id(argv):
    chosen = []
    skip = False
    for item in argv[2:]:
        if skip:
            skip = False
            continue
        if item == "--scope":
            skip = True
            continue
        if item.startswith("-"):
            continue
        chosen.append(item)
    if len(chosen) != 1:
        save(1)
    return chosen[0]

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
    elif args[:3] == ["plugin", "marketplace", "update"]:
        pass
    elif args[:2] == ["plugin", "update"]:
        plugin_id = chosen_id(args)
        if not any(item.get("id") == plugin_id for item in state["claude_plugins"]):
            save(1)
    elif args[:2] == ["plugin", "install"]:
        plugin_id = chosen_id(args)
        state["claude_plugins"] = drop(state["claude_plugins"], plugin_id, "id")
        state["claude_plugins"].append({"id": plugin_id})
    elif args[:2] == ["plugin", "uninstall"]:
        plugin_id = chosen_id(args)
        state["claude_plugins"] = drop(state["claude_plugins"], plugin_id, "id")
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
        plugin_id = chosen_id(args)
        state["codex_plugins"] = drop(state["codex_plugins"], plugin_id, "pluginId")
        state["codex_plugins"].append({"pluginId": plugin_id})
    elif args[:2] == ["plugin", "remove"]:
        plugin_id = chosen_id(args)
        state["codex_plugins"] = drop(state["codex_plugins"], plugin_id, "pluginId")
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


class InstallFixture(unittest.TestCase):
    root: Path
    bin: Path
    state_path: Path

    @override
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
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
        host_stub = self.root / "host_stub.py"
        host_stub.write_text(HOST_STUB)
        for name in ("claude", "codex", "grok", "agy", "agent-ops"):
            stub = self.bin / name
            stub.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(host_stub))} "$0" "$@"\n')
            stub.chmod(0o755)
        for name in ("uv", "systemctl", "quickshell"):
            stub = self.bin / name
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "${0##*/}" >> "$INSTALL_TEST_FORBIDDEN"\nexit 1\n')
            stub.chmod(0o755)
        for name in (
            "cp",
            "dirname",
            "env",
            "find",
            "flock",
            "git",
            "install",
            "jq",
            "just",
            "mkdir",
            "mktemp",
            "mv",
            "python3",
            "rm",
            "sh",
        ):
            source = shutil.which(name, path=os.defpath) or shutil.which(name)
            if source is None:
                self.fail(f"missing required test command: {name}")
            (self.bin / name).symlink_to(source)

    def state(self) -> HostState:
        # The stubs exclusively write this object-shaped state file.
        return cast("HostState", json.loads(self.state_path.read_text()))

    def install(self, *args: str, script: Path = INSTALL) -> subprocess.CompletedProcess[str]:
        return self.run_installer(["/bin/sh", str(script), *args])

    def run_installer(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        forbidden = self.root / "forbidden.log"
        environment = {key: value for key, value in os.environ.items() if not key.startswith(("XDG_", "UV_"))}
        dirs = {
            "HOME": "home",
            "XDG_CACHE_HOME": "cache",
            "XDG_CONFIG_HOME": "config",
            "XDG_CONFIG_DIRS": "config-dirs",
            "XDG_DATA_HOME": "data",
            "XDG_DATA_DIRS": "data-dirs",
            "XDG_RUNTIME_DIR": "runtime",
            "XDG_STATE_HOME": "state",
            "UV_CACHE_DIR": "uv-cache",
            "UV_TOOL_DIR": "uv-tools",
            "UV_TOOL_BIN_DIR": "uv-bin",
        }
        environment.update({key: str(self.root / path) for key, path in dirs.items()})
        environment.update(
            {
                "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.root / 'runtime/bus'}",
                "INSTALL_TEST_FORBIDDEN": str(forbidden),
                "INSTALL_TEST_STATE": str(self.state_path),
                "PATH": str(self.bin),
            }
        )
        result = subprocess.run(
            command,
            cwd=INSTALL.parent,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )
        if forbidden.exists():
            self.fail(f"installer tried host commands:\n{forbidden.read_text()}")
        return result

    def host_calls(self, host: str) -> list[list[str]]:
        return [call for call in self.state()["calls"] if call[0] == host]

    def assert_no_writes(self) -> None:
        for host in ("claude", "codex", "grok", "agy", "agent-ops"):
            self.assertFalse(self.host_calls(host), host)
        self.assertFalse((self.root / "data").exists())
        self.assertFalse((self.root / "home").exists())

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
