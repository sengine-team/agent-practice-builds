from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Protocol, override, runtime_checkable


def install_script(help_text: str) -> str:
    body = help_text.replace("'", "'\"'\"'")
    return (
        "#!/bin/sh\n"
        'case "${1-}" in\n'
        "--help|-h)\n"
        f"    printf '%s\\n' '{body}'\n"
        "    exit 0\n"
        "    ;;\n"
        "esac\n"
        "exit 1\n"
    )

FULL_HELP = "\n".join(
    (
        "Usage: ./install.sh [--dry-run] [--host name] [-h|--help] {stage,purge}",
        "Commands:",
        "  stage    copy files",
        "  purge    remove files",
    )
)
COVERED = "\n".join(
    (
        "Run ./install.sh --dry-run and ./install.sh --host and ./install.sh -h and ./install.sh --help.",
        "Run ./install.sh stage and ./install.sh purge.",
        "Run just ci and just test.",
    )
)


@runtime_checkable
class Checker(Protocol):
    def main(self, argv: list[str] | None = None) -> int: ...


def load_checker() -> Checker:
    path = Path(__file__).resolve().parents[1] / "scripts" / "feature_drift.py"
    spec = importlib.util.spec_from_file_location("feature_drift_under_test", path)
    if spec is None or spec.loader is None:
        raise AssertionError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not isinstance(module, Checker):
        raise AssertionError("feature_drift.main is missing")
    return module


class FeatureDriftTests(unittest.TestCase):
    checker: Checker

    @classmethod
    @override
    def setUpClass(cls) -> None:
        cls.checker = load_checker()

    def run_checker(self, argv: list[str]) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.checker.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def make_repo(
        self,
        help_text: str | None = FULL_HELP,
        justfile: str | None = "ci:\n    true\n\ntest:\n    true\n",
        docs: dict[str, str] | None = None,
        extra: dict[str, str] | None = None,
    ) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        root = Path(tmp.name)
        if help_text is not None:
            script = root / "install.sh"
            script.write_text(install_script(help_text))
            script.chmod(0o755)
        feature_docs = root / "docs" / "features"
        feature_docs.mkdir(parents=True)
        for name, text in (docs or {"build-tools.md": COVERED}).items():
            (feature_docs / name).write_text(text)
        if justfile is not None:
            (root / "justfile").write_text(justfile)
        for rel, text in (extra or {}).items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            if path.suffix == ".sh" or rel.startswith("bin/"):
                path.chmod(0o755)
        return tmp, root

    def test_aligned_surfaces_exit_zero_even_when_strict(self) -> None:
        tmp, root = self.make_repo()
        self.addCleanup(tmp.cleanup)
        for args in ([str(root)], ["--strict", str(root)], []):
            with self.subTest(args=args):
                argv = args or None
                if argv is None:
                    old = sys.argv
                    sys.argv = ["feature_drift", str(root)]
                    try:
                        code, out, err = self.run_checker_default()
                    finally:
                        sys.argv = old
                else:
                    code, out, err = self.run_checker(argv)
                self.assertEqual((code, out, err), (0, "", ""))

    def run_checker_default(self) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.checker.main(None)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_reports_undocumented_surfaces_and_strict_exits_nonzero(self) -> None:
        help_text = FULL_HELP + "\n  wipe     delete files\n--uninstall\n"
        justfile = "ci:\n    true\n\ntest:\n    true\n\nlint:\n    true\n"
        tmp, root = self.make_repo(help_text=help_text, justfile=justfile)
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out,
            "\n".join(
                (
                    "undocumented flag --uninstall (./install.sh)",
                    "undocumented subcommand wipe (./install.sh)",
                    "undocumented recipe lint",
                    "",
                )
            ),
        )
        strict, strict_out, strict_err = self.run_checker(["--strict", str(root)])
        self.assertEqual((strict, strict_out, strict_err), (1, out, ""))

    def test_reports_removed_surfaces_only_when_docs_name_that_command(self) -> None:
        docs = {
            "build-tools.md": "\n".join(
                (
                    COVERED,
                    "The shared flag --dry-run stays documented without a command on this line.",
                    "A checker flag --checker-only is not claimed for the installer.",
                    "Run ./install.sh --gone and ./install.sh vanish.",
                    "Run just retired.",
                )
            )
        }
        tmp, root = self.make_repo(docs=docs)
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root), "--strict"])
        self.assertEqual(err, "")
        self.assertEqual(code, 1)
        self.assertEqual(
            out,
            "\n".join(
                (
                    "removed flag --gone (./install.sh)",
                    "removed subcommand vanish (./install.sh)",
                    "removed recipe retired",
                    "",
                )
            ),
        )

    def test_option_choices_are_not_subcommands_and_readme_counts(self) -> None:
        help_text = "Usage: ./install.sh [--host {auto,all}] [-h|--help]\n"
        docs = {"README.md": "Run ./install.sh --host and ./install.sh -h and ./install.sh --help.\n"}
        tmp, root = self.make_repo(help_text=help_text, justfile=None, docs=docs)
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root), "--strict"])
        self.assertEqual((code, out, err), (0, "", ""))

    def test_usage_braces_and_command_section_are_both_subcommands(self) -> None:
        braced = "usage: ./install.sh [-h] {add,remove}\n"
        listed = "Usage: ./install.sh [options]\nCommands:\n  add\n  remove\n"
        cases = ((braced, "Run ./install.sh -h.\n"), (listed, "See ./install.sh.\n"))
        for help_text, doc in cases:
            with self.subTest(help_text=help_text):
                tmp, root = self.make_repo(help_text=help_text, justfile=None, docs={"one.md": doc})
                self.addCleanup(tmp.cleanup)
                code, out, err = self.run_checker([str(root)])
                self.assertEqual(err, "")
                self.assertEqual(code, 0)
                self.assertEqual(
                    out,
                    "\n".join(
                        (
                            "undocumented subcommand add (./install.sh)",
                            "undocumented subcommand remove (./install.sh)",
                            "",
                        )
                    ),
                )

    def test_custom_command_replaces_install_sh_and_reads_stderr_help(self) -> None:
        tool = "#!/bin/sh\nprintf '%s\\n' 'Usage: tool [--only-tool]' >&2\n"
        tmp, root = self.make_repo(
            help_text="Usage: ./install.sh [--only-install]\n",
            justfile=None,
            docs={"one.md": "\n"},
            extra={"bin/tool": tool},
        )
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root), "--command", "bin/tool"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "undocumented flag --only-tool (bin/tool)\n")
        self.assertNotIn("only-install", out)

    def test_later_script_argument_is_not_the_command_name(self) -> None:
        script = "\n".join(
            (
                "#!/bin/sh",
                'for arg in "$@"; do',
                '    if [ "$arg" = "--help" ]; then',
                "        printf '%s\\n' 'Usage: ./install.sh [--keep]'",
                "        exit 0",
                "    fi",
                "done",
                "exit 1",
                "",
            )
        )
        docs = "\n".join(
            (
                "Run sh --from-interpreter.",
                "Run ./install.sh --keep and ./install.sh --gone.",
                "The argument extra.py --stolen is a different file.",
            )
        )
        tmp, root = self.make_repo(
            help_text=None,
            justfile=None,
            docs={"one.md": docs},
            extra={"install.sh": script},
        )
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker(
            [str(root), "--strict", "--command", "sh ./install.sh --config extra.py"]
        )
        self.assertEqual(
            (code, out, err),
            (1, "removed flag --gone (sh ./install.sh --config extra.py)\n", ""),
        )

    def test_just_recipe_names_ignore_arguments(self) -> None:
        justfile = "test *args:\n    true\n\nlint:\n    true\n"
        tmp, root = self.make_repo(help_text=None, justfile=justfile, docs={"one.md": "Run just test.\n"})
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual((code, out, err), (0, "undocumented recipe lint\n", ""))

    def test_missing_justfile_makes_documented_recipes_removed(self) -> None:
        tmp, root = self.make_repo(help_text=None, justfile=None, docs={"one.md": "Run just ci.\n"})
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual((code, out, err), (0, "removed recipe ci\n", ""))

    def test_recipe_name_must_follow_just_on_the_same_line(self) -> None:
        docs = "Run just\nci today.\nSee just retired.\n"
        tmp, root = self.make_repo(help_text=None, justfile="ci:\n    true\n", docs={"one.md": docs})
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual(
            (code, out, err),
            (0, "undocumented recipe ci\nremoved recipe retired\n", ""),
        )

    def test_usage_and_inspection_failures_exit_two(self) -> None:
        self.assertEqual(self.run_checker([])[0], 2)
        self.assertEqual(self.run_checker(["--strict"])[0], 2)
        missing, missing_out, _missing_err = self.run_checker(["/no/such/feature-drift-repo"])
        self.assertEqual((missing, missing_out), (2, ""))
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(tmp.cleanup)
        file_path = Path(tmp.name) / "file"
        file_path.write_text("x")
        self.assertEqual(self.run_checker([str(file_path)])[0], 2)
        broken, root = self.make_repo(help_text="Usage: ./install.sh\n", justfile="((( not a justfile\n", docs={"one.md": "\n"})
        self.addCleanup(broken.cleanup)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("just --list", err)
        failing = root / "install.sh"
        failing.write_text("#!/bin/sh\nexit 1\n")
        failing.chmod(0o755)
        (root / "justfile").unlink()
        failed, failed_out, failed_err = self.run_checker([str(root), "--command", ""])
        self.assertEqual(failed, 2)
        self.assertEqual(failed_out, "")
        self.assertIn("command", failed_err)
        code, out, err = self.run_checker([str(root)])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("install.sh", err)

    def test_help_lists_strict_and_command(self) -> None:
        code, out, err = self.run_checker(["--help"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("--strict", out)
        self.assertIn("--command", out)
        self.assertIn("repo", out)


class FeatureDriftScriptTests(unittest.TestCase):
    def test_script_entry_point_matches_main(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "feature_drift.py"
        proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--strict", proc.stdout)
        self.assertEqual(proc.stderr, "")
