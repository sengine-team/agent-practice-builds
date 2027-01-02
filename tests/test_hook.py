from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any, final, override
from unittest import mock

from plugin.hooks import remind

if TYPE_CHECKING:
    from collections.abc import Mapping

MAPPING = "# agent-practice-builds: pytest\nverify-tests *args:\n    pytest \"$@\"\n"


@final
class ReminderTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.addCleanup((temp := tempfile.TemporaryDirectory()).cleanup)
        self.root, self.justfile = Path(temp.name), Path(temp.name) / "justfile"
        self.justfile.write_text(MAPPING)

    def invoke(self, event: Mapping[str, object], *options: str, extra: Mapping[str, str] | None = None) -> Any:
        return json.loads(subprocess.run(["python3", "-I", Path(__file__).resolve().parents[1] / "plugin/hooks/remind.py", *options], input=json.dumps(event), capture_output=True, text=True, check=True, cwd=self.root, env=os.environ | {"PLUGIN_DATA": str(self.root / "data")} | dict(extra or {})).stdout or "{}")

    def test_each_host_preserves_arguments(self) -> None:
        for payload in ({"tool_input": {"command": "uv run python3 -m pytest -k 'one or two' -v"}}, {"tool_input": {"cmd": "uv run python3 -m pytest -k 'one or two' -v"}}, {"toolInput": {"command": "uv run python3 -m pytest -k 'one or two' -v"}}, {"toolCall": {"args": {"CommandLine": "uv run python3 -m pytest -k 'one or two' -v", "Cwd": str(self.root)}}}):
            reply = self.invoke(payload)
            self.assertTrue(("toolCall" not in payload or reply["decision"] == "allow") and str(reply["reason"] if "toolCall" in payload else reply["hookSpecificOutput"]["additionalContext"]).endswith("just verify-tests -k 'one or two' -v"))

    def test_agy_delivers_once_in_the_right_conversation(self) -> None:
        event = {"conversationId": "10000000-0000-4000-8000-000000000001"}
        self.invoke(event | {"toolCall": {"args": {"CommandLine": "pytest -k smoke"}}})
        self.assertEqual(self.invoke({"conversationId": "10000000-0000-4000-8000-000000000002"}, "--deliver"), {})
        self.assertTrue(self.invoke(event, "--deliver")["injectSteps"][0]["systemMessage"]["systemMessage"].endswith("just verify-tests -k smoke"))
        self.assertEqual(self.invoke(event, "--deliver"), {})

    def test_reminder_silence_cases(self) -> None:
        self.justfile.write_text(MAPPING.replace("\nverify-tests", '\n[doc("Run pytest.")]\nverify-tests'))
        self.assertTrue(self.invoke({"tool_input": {"command": "pytest -k smoke"}})["hookSpecificOutput"]["additionalContext"].endswith("just verify-tests -k smoke"))
        for body in ("verify-tests *args:\n", MAPPING + MAPPING, MAPPING.replace("agent-practice-builds", "unrecognized-marker")):
            self.justfile.write_text(body)
            self.assertEqual(self.invoke({"tool_input": {"command": "pytest"}}), {})
        self.justfile.write_text(MAPPING)
        for cmd in ("just test", "pytest --help", "echo pytest", "pytest && pwd"):
            self.assertEqual(self.invoke({"tool_input": {"cmd": cmd}}), {})
        (self.root / "other").mkdir()
        self.assertEqual(self.invoke({"cwd": str(self.root), "tool_input": {"cmd": "pytest tests/test_hook.py", "workdir": "other"}}), {})

    def test_raw_runners_blocked_unless_just_wait_or_opt_out(self) -> None:
        self.justfile.write_text("test *args:\nci:\ncheck:\n")
        for cmd in ("pytest", "uv run pytest", "cargo test", "cargo build", "cargo clippy", "npm test", "pnpm test", "vitest", "ctest", "go test", "shellspec", "pytest tests/*.py", "pytest -k 'a*'", "pytest ~/proj/t.py", "/usr/bin/uv run pytest", "uv run --locked pytest", "python3.12 -m pytest", "pnpm vitest", "npx vitest"):
            reason: Any = remind.handle({"cwd": str(self.root), "tool_input": {"cmd": cmd}})["hookSpecificOutput"]
            self.assertTrue(reason["permissionDecision"] == "deny" and "just test" in reason["permissionDecisionReason"] and "wait-for-cpu" in reason["permissionDecisionReason"])
        self.assertEqual([remind.handle({"cwd": str(self.root), "tool_input": {"cmd": cmd}}) for cmd in ("just test", "just ci", "wait-for-cpu pytest tests/test_hook.py")], [{}, {}, {}])
        self.assertEqual(self.invoke({"tool_input": {"cmd": "pytest"}}, extra={"AGENT_PRACTICE_BUILDS_ALLOW_RAW_TEST": "1"}), {})
        for payload in ({"tool_input": {"command": "pytest"}}, {"toolInput": {"command": "pytest"}}, {"toolCall": {"args": {"CommandLine": "pytest"}}}):
            reply = self.invoke(payload)
            self.assertEqual(reply["decision"] if "toolCall" in payload else reply["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("just test", self.invoke({"cwd": str((self.root / "pkg").mkdir() or self.root / "pkg"), "tool_input": {"cmd": "pytest"}})["hookSpecificOutput"]["permissionDecisionReason"])
        self.justfile.unlink()
        (stub := self.root / "bin" / ("wait-for-cpu.exe" if os.name == "nt" else "wait-for-cpu")).parent.mkdir()
        stub.write_bytes(b"")
        stub.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(stub.parent) + os.pathsep + os.environ.get("PATH", "")}):
            for cmd in ("pytest", "vitest run", "pytest tests", "pytest ./tests", "pytest tests/", "pytest .", "pytest --maxfail 1", "go test -count 1", "go test -timeout 30s", "go test -coverprofile ./cover.out", "cargo test --jobs 4", "cargo build --target x86_64-unknown-linux-gnu", "cargo build --target-dir /tmp/build"):
                reason = remind.handle({"cwd": str(self.root), "tool_input": {"cmd": cmd}})["hookSpecificOutput"]
                self.assertTrue(reason["permissionDecision"] == "deny" and "wait-for-cpu" in reason["permissionDecisionReason"])
            self.assertEqual([remind.handle({"cwd": str(self.root), "tool_input": {"cmd": cmd}}) for cmd in ("pytest tests/test_hook.py", "go test -run TestFoo")], [{}, {}])
        self.assertEqual(self.invoke({"tool_input": {"cmd": "pytest"}}, extra={"PATH": os.pathsep.join(item for item in os.environ.get("PATH", "").split(os.pathsep) if item and not Path(item, "wait-for-cpu").exists() and not Path(item, "wait-for-cpu.exe").exists())}), {})
