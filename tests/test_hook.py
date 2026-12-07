from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any, override
from unittest.mock import patch

from plugin.hooks import remind

if TYPE_CHECKING:
    from collections.abc import Mapping

HOOK = Path(__file__).resolve().parents[1] / "plugin/hooks/remind.py"
MAPPING = "# agent-practice-builds: pytest\nverify-tests *args:\n    pytest \"$@\"\n"


class ReminderTests(unittest.TestCase):
    root: Path
    justfile: Path

    @override
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.justfile = self.root / "justfile"
        self.justfile.write_text(MAPPING)

    def invoke(self, event: Mapping[str, object], *options: str) -> Any:  # the hook's parsed JSON reply
        result = subprocess.run(["python3", "-I", HOOK, *options], input=json.dumps(event),
                                capture_output=True, text=True, check=True, cwd=self.root,
                                env=os.environ | {"PLUGIN_DATA": str(self.root / "data")})
        return json.loads(result.stdout or "{}")

    def test_each_host_preserves_arguments(self) -> None:
        cmd = "uv run python3 -m pytest -k 'one or two' -v"
        for payload in ({"tool_input": {"command": cmd}}, {"tool_input": {"cmd": cmd}},
                        {"toolInput": {"command": cmd}}, {"toolCall": {"args": {"CommandLine": cmd, "Cwd": str(self.root)}}}):
            with self.subTest(host=list(payload)):
                reply = self.invoke(payload)
                if "toolCall" in payload:
                    self.assertEqual(reply["decision"], "allow")
                    text = reply["reason"]
                else:
                    text = reply["hookSpecificOutput"]["additionalContext"]
                self.assertTrue(text.endswith("just verify-tests -k 'one or two' -v"))

    def test_agy_delivers_once_in_the_right_conversation(self) -> None:
        event = {"conversationId": "10000000-0000-4000-8000-000000000001"}
        other = {"conversationId": "10000000-0000-4000-8000-000000000002"}
        self.invoke(event | {"toolCall": {"args": {"CommandLine": "pytest -k smoke"}}})
        self.assertEqual(self.invoke(other, "--deliver"), {})
        message = self.invoke(event, "--deliver")["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertTrue(message.endswith("just verify-tests -k smoke"))
        self.assertEqual(self.invoke(event, "--deliver"), {})

    def test_doc_attribute_between_marker_and_recipe(self) -> None:
        self.justfile.write_text(MAPPING.replace("\nverify-tests", '\n[doc("Run pytest.")]\nverify-tests'))
        reply = self.invoke({"tool_input": {"command": "pytest -k smoke"}})
        self.assertTrue(reply["hookSpecificOutput"]["additionalContext"].endswith("just verify-tests -k smoke"))

    def test_opt_out_and_ambiguous_maps(self) -> None:
        unrecognized_mapping = MAPPING.replace("agent-practice-builds", "unrecognized-marker")
        for body in ("test *args:\n", MAPPING + MAPPING, unrecognized_mapping):
            self.justfile.write_text(body)
            self.assertEqual(self.invoke({"tool_input": {"command": "pytest"}}), {})

    def test_unrelated_commands(self) -> None:
        for cmd in ("just test", "pytest --help", "echo pytest", "pytest && pwd"):
            self.assertEqual(self.invoke({"tool_input": {"cmd": cmd}}), {})

    def test_explicit_workdir_overrides_session(self) -> None:
        subdir = self.root / "other"
        subdir.mkdir()
        reply = self.invoke({"cwd": str(self.root), "tool_input": {"cmd": "pytest", "workdir": "other"}})
        self.assertEqual(reply, {})


class ReminderUnitTests(unittest.TestCase):
    def test_reminder_and_dispatch_in_process(self) -> None:
        want = "Use the project's scratch settings with just verify-tests -q"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "justfile").write_text(MAPPING)
            for cmd in ("uv run python -m pytest -q", "python3 -m pytest -q"):
                self.assertEqual(remind.reminder(cmd, root), want)
            for ignored in ("pytest --help", "pytest -h", "pytest --version", "pytest && echo hi", "python3 foo.py", "uv run echo hi"):
                self.assertIsNone(remind.reminder(ignored, root))
            for alt in ("Justfile", ".justfile"):
                alt_dir = root / f"dir_{alt.strip('.')}"
                alt_dir.mkdir()
                (alt_dir / alt).write_text(MAPPING)
                self.assertIsNotNone(remind.reminder("pytest -q", alt_dir))
            hook_out = {"hookEventName": "PreToolUse", "additionalContext": want}
            self.assertEqual(remind.handle({"cwd": str(root), "toolInput": {"command": "pytest -q"}}), {"hookSpecificOutput": hook_out})
            self.assertEqual(remind.handle({"cwd": str(root), "tool_input": {"cmd": "pytest -q", "workdir": "dir_Justfile"}})["hookSpecificOutput"], hook_out)
            self.assertRaises(TypeError, remind.json_object, "bad")
            self.assertRaises(TypeError, remind.optional_text, 123)
            self.assertIsNone(remind.optional_text(""))
            ev: dict[str, object] = {"conversationId": "10000000-0000-4000-8000-000000000001"}
            with patch.dict(os.environ, {"PLUGIN_DATA": str(root / "data")}):
                self.assertEqual(remind.dispatch(ev, True), {})
                self.assertEqual(remind.dispatch(ev | {"cwd": str(root), "toolCall": {"args": {"CommandLine": "pytest -q"}}}, False)["decision"], "allow")
                self.assertIn("just verify-tests -q", str(remind.dispatch(ev, True)))
                self.assertEqual(remind.dispatch(ev, True), {})
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PLUGIN_DATA", None)
                self.assertEqual(remind.agy_pending(ev).parent, Path.home() / ".cache/agent-practice-builds")
