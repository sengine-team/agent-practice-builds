from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALL = Path(__file__).resolve().parents[1] / "install.sh"
PLUGIN = "agent-practice-builds@agent-practice-builds-local"
CODEX = '#!/bin/sh\nprintf "codex %s\\n" "$*" >>"$LOG"\n'
AGENT_OPS = '#!/bin/sh\ncase "$*" in *--help*) printf "%s\\n" "$HELP"; exit 0 ;; esac\nprintf "agent-ops %s\\n" "$*" >>"$LOG"\nexit "$STATUS"\n'


class InstallCodexTrustTests(unittest.TestCase):
    def install(self, agent_ops: bool, help_text: str = "--plugin NAME", status: int = 0) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
            root = Path(tmp)
            (root / "dirname").symlink_to("/usr/bin/dirname")
            for name, body in (("codex", CODEX), ("agent-ops", AGENT_OPS))[: 2 if agent_ops else 1]:
                (root / name).write_text(body)
                (root / name).chmod(0o755)
            log = root / "calls.log"
            env = {"PATH": str(root), "LOG": str(log), "HELP": help_text, "STATUS": str(status)}
            proc = subprocess.run(["/bin/sh", str(INSTALL), "codex"], env=env, capture_output=True, text=True, check=False)
            return proc, (log.read_text().splitlines() if log.exists() else [])

    def test_trusts_hooks_when_agent_ops_supports_plugin(self) -> None:
        proc, calls = self.install(agent_ops=True)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertEqual(calls, [f"codex plugin marketplace add {INSTALL.parent}", f"codex plugin add {PLUGIN}", f"agent-ops trust-codex-hooks --plugin {PLUGIN}"])

    def test_warns_once_when_agent_ops_missing_or_lacks_plugin(self) -> None:
        for name, proc_calls in (("missing", self.install(agent_ops=False)), ("no_plugin", self.install(agent_ops=True, help_text="usage: trust-codex-hooks"))):
            with self.subTest(name=name):
                proc, calls = proc_calls
                self.assertEqual((proc.returncode, len(proc.stderr.splitlines()), calls[-1]), (0, 1, f"codex plugin add {PLUGIN}"))
                self.assertIn("warning: agent-ops trust-codex-hooks --plugin is unavailable", proc.stderr)

    def test_failing_trust_command_fails_install_with_its_status(self) -> None:
        proc, calls = self.install(agent_ops=True, status=7)
        self.assertEqual((proc.returncode, calls[-1]), (7, f"agent-ops trust-codex-hooks --plugin {PLUGIN}"))
