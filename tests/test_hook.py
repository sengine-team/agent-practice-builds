import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "plugin/hooks/remind.py"
MAPPING = "# agent-practice-builds: pytest\nverify-tests *args:\n    pytest \"$@\"\n"


class ReminderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.justfile = self.root / "justfile"
        self.justfile.write_text(MAPPING)

    def invoke(self, event, *options):
        result = subprocess.run(["python3", "-I", HOOK, *options], input=json.dumps(event),
                                capture_output=True, text=True, check=True, cwd=self.root,
                                env=os.environ | {"PLUGIN_DATA": str(self.root / "data")})
        return json.loads(result.stdout or "{}")

    def test_each_host_preserves_arguments(self):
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

    def test_agy_delivers_once_in_the_right_conversation(self):
        event = {"conversationId": "10000000-0000-4000-8000-000000000001"}
        other = {"conversationId": "10000000-0000-4000-8000-000000000002"}
        self.invoke(event | {"toolCall": {"args": {"CommandLine": "pytest -k smoke"}}})
        self.assertEqual(self.invoke(other, "--deliver"), {})
        message = self.invoke(event, "--deliver")["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertTrue(message.endswith("just verify-tests -k smoke"))
        self.assertEqual(self.invoke(event, "--deliver"), {})

    def test_doc_attribute_between_marker_and_recipe(self):
        self.justfile.write_text(MAPPING.replace("\nverify-tests", '\n[doc("Run pytest.")]\nverify-tests'))
        reply = self.invoke({"tool_input": {"command": "pytest -k smoke"}})
        self.assertTrue(reply["hookSpecificOutput"]["additionalContext"].endswith("just verify-tests -k smoke"))

    def test_opt_out_and_ambiguous_maps(self):
        unrecognized_mapping = MAPPING.replace("agent-practice-builds", "unrecognized-marker")
        for body in ("test *args:\n", MAPPING + MAPPING, unrecognized_mapping):
            self.justfile.write_text(body)
            self.assertEqual(self.invoke({"tool_input": {"command": "pytest"}}), {})

    def test_unrelated_commands(self):
        for cmd in ("just test", "pytest --help", "echo pytest", "pytest && pwd"):
            self.assertEqual(self.invoke({"tool_input": {"cmd": cmd}}), {})

    def test_explicit_workdir_overrides_session(self):
        subdir = self.root / "other"
        subdir.mkdir()
        reply = self.invoke({"cwd": str(self.root), "tool_input": {"cmd": "pytest", "workdir": "other"}})
        self.assertEqual(reply, {})
