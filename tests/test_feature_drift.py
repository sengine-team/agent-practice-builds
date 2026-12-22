from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "feature_drift.py"
HELP = (
    "Usage: ./install.sh [--use_cache] [-h|--help] {stage,purge}\nCommands:\n  stage  copy\n  purge  remove"
)
DOCS = "Run ./install.sh --use_cache and ./install.sh -h and ./install.sh --help.\nRun ./install.sh stage and ./install.sh purge.\nRun just ci and just test."


def shell_help(text: str) -> str:
    escaped = text.replace("'", "'\"'\"'")
    return f"#!/bin/sh\ncase \"${{1-}}\" in --help) printf '%s\\n' '{escaped}' ;; *) exit 1 ;; esac\n"


class FeatureDriftTests(unittest.TestCase):
    def make_repo(
        self,
        help_text: str | None = HELP,
        justfile: str | None = "ci:\n    true\n\ntest:\n    true\n",
        docs: str = DOCS,
        extra: dict[str, str] | None = None,
    ) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        root = Path(temporary.name)
        if help_text is not None:
            install = root / "install.sh"
            install.write_text(shell_help(help_text))
            install.chmod(0o755)
        features = root / "docs" / "features"
        features.mkdir(parents=True)
        (features / "build-tools.md").write_text(docs)
        if justfile is not None:
            (root / "justfile").write_text(justfile)
        for relative, content in (extra or {}).items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            path.chmod(0o755)
        return temporary, root

    def run_checker(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_aligned_surfaces_are_clean_in_strict_mode(self) -> None:
        temporary, root = self.make_repo()
        self.addCleanup(temporary.cleanup)
        result = self.run_checker("--strict", str(root))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_reports_undocumented_and_removed_surfaces(self) -> None:
        docs = DOCS + "\nRun ./install.sh --gone and ./install.sh vanish.\nRun just retired."
        temporary, root = self.make_repo(
            HELP + "\n  wipe  delete\n--uninstall\n",
            "ci:\n    true\n\ntest:\n    true\n\nlint:\n    true\n",
            docs,
        )
        self.addCleanup(temporary.cleanup)
        result = self.run_checker("--strict", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout,
            "undocumented flag --uninstall (./install.sh)\nundocumented subcommand wipe (./install.sh)\nundocumented recipe lint\nremoved flag --gone (./install.sh)\nremoved subcommand vanish (./install.sh)\nremoved recipe retired\n",
        )

    def test_flags_keep_their_full_identity(self) -> None:
        temporary, root = self.make_repo(
            "Usage: ./install.sh [--use_disk] [-verbose]\n",
            None,
            "--use_cache is used by ./install.sh.\n",
        )
        self.addCleanup(temporary.cleanup)
        result = self.run_checker(str(root))
        self.assertEqual(
            result.stdout,
            "undocumented flag --use_disk (./install.sh)\nremoved flag --use_cache (./install.sh)\n",
        )

    def test_subcommands_handle_choices_and_indentation(self) -> None:
        help_text = "Usage: ./install.sh [--host {auto,all}] {add,remove}\nCommands:\n      launch  description\n        wrapped line\n      halt\n"
        temporary, root = self.make_repo(help_text, None, "Run ./install.sh --host.\n")
        self.addCleanup(temporary.cleanup)
        result = self.run_checker(str(root))
        self.assertEqual(
            result.stdout,
            "undocumented subcommand add (./install.sh)\nundocumented subcommand halt (./install.sh)\nundocumented subcommand launch (./install.sh)\nundocumented subcommand remove (./install.sh)\n",
        )

    def test_custom_module_command_and_stream_boundary(self) -> None:
        module = (
            "import sys\nprint('Usage: package {foo} --left', end='')\nprint('--right', file=sys.stderr)\n"
        )
        temporary, root = self.make_repo(
            None,
            None,
            "Run python -m package foo and python -m package --gone.\n",
            {"package.py": module},
        )
        self.addCleanup(temporary.cleanup)
        result = self.run_checker(str(root), "--command", "python -m package")
        self.assertEqual(
            (result.returncode, result.stdout),
            (
                0,
                "undocumented flag --left (python -m package)\n"
                "undocumented flag --right (python -m package)\n"
                "removed flag --gone (python -m package)\n",
            ),
        )

    def test_recipes_and_missing_justfile(self) -> None:
        temporary, root = self.make_repo(
            None,
            "test *args:\n    true\n\nlint:\n    true\n",
            "Run just\ntest today.\nSee just retired.",
        )
        self.addCleanup(temporary.cleanup)
        self.assertEqual(
            self.run_checker(str(root)).stdout,
            "undocumented recipe lint\nundocumented recipe test\nremoved recipe retired\n",
        )
        (root / "justfile").unlink()
        self.assertEqual(
            self.run_checker(str(root)).stdout,
            "removed recipe retired\n",
        )

    def test_invalid_input_and_external_doc_link(self) -> None:
        temporary, root = self.make_repo(None, None, "Run just visible.\n")
        self.addCleanup(temporary.cleanup)
        outside = root / "outside.md"
        outside.write_text("Run just hidden.\n")
        (root / "docs" / "features" / "linked.md").symlink_to(outside)
        for command, reason in (("'", "invalid command"), (" ", "empty"), ("./missing-tool", "failed")):
            with self.subTest(command=command):
                result = self.run_checker(str(root), "--command", command)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn(reason, result.stderr)
        self.assertEqual(self.run_checker(str(root)).stdout, "removed recipe visible\n")
        (root / "docs").rename(root / "outside-docs")
        (root / "docs").symlink_to(root / "outside-docs", target_is_directory=True)
        result = self.run_checker("--strict", str(root))
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_usage_and_just_failures_exit_two(self) -> None:
        self.assertEqual(self.run_checker().returncode, 2)
        self.assertEqual(self.run_checker("/no/such/repository").returncode, 2)
        temporary, root = self.make_repo("Usage: ./install.sh\n", "((( broken\n", "")
        self.addCleanup(temporary.cleanup)
        result = self.run_checker(str(root))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("just --list", result.stderr)
        (root / "install.sh").write_text("#!/bin/sh\nexit 3\n")
        result = self.run_checker(str(root))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("./install.sh --help exited 3", result.stderr)

    def test_repeated_custom_commands_and_readme_claims(self) -> None:
        install = "#!/bin/sh\nfor item in \"$@\"; do [ \"$item\" = --help ] && printf '%s\\n' 'Usage: ./install.sh [--keep]' && exit; done\nexit 1\n"
        tool = "#!/bin/sh\nprintf '%s\\n' 'Usage: tool [--tool]'\n"
        docs = "Run ./install.sh --keep and ./install.sh --gone.\nOther --stolen does not belong to either command."
        temporary, root = self.make_repo(None, None, docs, {"install.sh": install, "bin/tool": tool})
        self.addCleanup(temporary.cleanup)
        (root / "docs" / "features" / "README.md").write_text("Run bin/tool --tool and bin/tool --old.")
        result = self.run_checker(
            str(root),
            "--command",
            "sh ./install.sh --config extra.py",
            "--command",
            "bin/tool",
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout,
            "removed flag --gone (sh ./install.sh --config extra.py)\nremoved flag --old (bin/tool)\n",
        )


class FeatureDriftScriptTests(unittest.TestCase):
    def test_help_entry_point(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("--strict", result.stdout)
