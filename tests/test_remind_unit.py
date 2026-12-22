from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from plugin.hooks import remind

MAPPING = '# agent-practice-builds: pytest\nverify-tests *args:\n    pytest "$@"\n'
WANT = "Use the project's scratch settings with just verify-tests -q"
WANT_X = "Use the project's scratch settings with just verify-tests -k X"
HOOK_OUT = {"hookEventName": "PreToolUse", "additionalContext": WANT}
CONV = "10000000-0000-4000-8000-000000000001"


class ReminderUnitTests(unittest.TestCase):
    def test_reminder_parsing_and_justfile_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "justfile").write_text(MAPPING)
            for cmd in ("uv run python -m pytest -q", "python3 -m pytest -q"):
                self.assertEqual(remind.reminder(cmd, root), WANT)
            self.assertEqual(remind.reminder("pytest -k X", root), WANT_X)
            for ignored in (
                "pytest --help",
                "pytest -h",
                "pytest --version",
                "pytest && echo hi",
                "python3 foo.py",
                "foo -m pytest",
                "uv run echo hi",
            ):
                self.assertIsNone(remind.reminder(ignored, root))
            # Names must stay distinct on volumes that ignore case (macOS, Windows).
            for dirname, alt in (("capital-justfile", "Justfile"), ("dot-justfile", ".justfile")):
                alt_dir = root / dirname
                alt_dir.mkdir()
                (alt_dir / alt).write_text(MAPPING)
                self.assertEqual(remind.reminder("pytest -q", alt_dir), WANT)

    def test_handle_payloads_and_workdirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            (sub / "justfile").write_text(MAPPING)
            self.assertEqual(remind.handle({}), {})
            self.assertEqual(remind.handle({"cwd": str(sub), "toolInput": {"command": "pytest -q"}}), {"hookSpecificOutput": HOOK_OUT})
            for key in ("Cwd", "workdir", "cwd"):
                reply = remind.handle({"cwd": str(root), "tool_input": {"cmd": "pytest -q", key: "sub"}})
                self.assertEqual(reply, {"hookSpecificOutput": HOOK_OUT})
            self.assertRaises(TypeError, remind.json_object, "bad")
            self.assertRaises(TypeError, remind.optional_text, 123)
            self.assertIsNone(remind.optional_text(""))

    def test_agy_queue_pending_and_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "justfile").write_text(MAPPING)
            ev: dict[str, object] = {"conversationId": CONV}
            nested = root / "nested" / "data"
            with patch.dict(os.environ, {"PLUGIN_DATA": str(nested)}):
                pending = remind.agy_pending(ev)
                self.assertEqual(pending, nested / f"{CONV}.reminder")
                self.assertEqual(remind.dispatch(ev, True), {})
                # No conversationId: returns allow/reason but does not queue.
                no_id: dict[str, object] = {"cwd": str(root), "toolCall": {"args": {"CommandLine": "pytest -q"}}}
                self.assertEqual(remind.dispatch(no_id, False), {"decision": "allow", "reason": WANT})
                self.assertFalse(pending.exists())
                # Non-pytest command with conversationId: does not queue.
                non_pytest = ev | {"cwd": str(root), "toolCall": {"args": {"CommandLine": "echo hi"}}}
                self.assertEqual(remind.dispatch(non_pytest, False), {"decision": "allow"})
                self.assertFalse(pending.exists())
                # Pytest command with conversationId: queues atomically and delivers once.
                # Windows ignores mkdir mode, so the 0o700 check is POSIX-only.
                for _ in range(2):
                    reply = remind.dispatch(ev | no_id, False)
                    self.assertEqual(reply, {"decision": "allow", "reason": WANT})
                if os.name == "posix":
                    self.assertEqual(nested.stat().st_mode & 0o777, 0o700)
                self.assertEqual(remind.dispatch(ev, True), {"injectSteps": [{"systemMessage": {"systemMessage": WANT}}]})
                self.assertEqual(remind.dispatch(ev, True), {})
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PLUGIN_DATA", None)
                self.assertEqual(remind.agy_pending(ev), Path.home() / ".cache/agent-practice-builds" / f"{CONV}.reminder")
