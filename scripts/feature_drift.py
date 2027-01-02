"""Compare a repository's CLI help and just recipes with feature docs."""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from .feature_drift_parse import (
        claimed_in_docs,
        parse_flags,
        parse_just_list,
        parse_subcommands,
        recipe_names,
    )
else:
    from feature_drift_parse import (
        claimed_in_docs,
        parse_flags,
        parse_just_list,
        parse_subcommands,
        recipe_names,
    )

if TYPE_CHECKING:
    from typing import Literal

    Kind = Literal["flag", "subcommand", "recipe"]
    Status = Literal["undocumented", "removed"]

_JUSTFILES = ("justfile", "Justfile", ".justfile")
_KIND_ORDER = {"flag": 0, "subcommand": 1, "recipe": 2}
_STATUS_ORDER = {"undocumented": 0, "removed": 1}


class InspectionError(Exception):
    """The repository's public surface could not be read."""


class ParsedArgs(argparse.Namespace):
    repo: Path
    strict: bool
    commands: list[str]
    sidecar: Path | None


@dataclass(frozen=True, slots=True)
class Options:
    repo: Path
    commands: tuple[str, ...]
    strict: bool
    sidecar: Path | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    status: Status
    kind: Kind
    name: str
    command: str = ""


def parse_options(argv: list[str]) -> Options:
    parser = argparse.ArgumentParser(prog="feature_drift", description="Compare CLI help and just recipes with docs/features.")
    parser.add_argument("repo", type=Path, help="repository to inspect")
    parser.add_argument("--strict", action="store_true", help="exit 1 when a surface is undocumented or removed")
    parser.add_argument("--command", dest="commands", action="append", default=[], metavar="COMMAND", help="command prefix to run with --help. Repeat for more than one command.")
    parser.add_argument("--sidecar", type=Path, default=None, help="sidecar build directory")
    namespace = ParsedArgs()
    parser.parse_args(argv, namespace)
    return Options(namespace.repo, tuple(namespace.commands), namespace.strict, namespace.sidecar)


def resolve_commands(repo: Path, commands: tuple[str, ...]) -> tuple[str, ...]:
    return commands or (("./install.sh",) if (repo / "install.sh").is_file() else ())


def command_marker(argv: list[str]) -> tuple[str, bool]:
    executable = Path(argv[0]).name
    is_python = re.fullmatch(r"python(?:[0-9.]+)?", executable) is not None
    if is_python or executable in {"sh", "bash"}:
        for index, argument in enumerate(argv[1:], 1):
            if is_python and argument == "-m" and index + 1 < len(argv):
                return argv[index + 1], True
            if not argument.startswith("-"):
                return Path(argument).name, False
    return executable, False


def run(repo: Path, argv: list[str], label: str, include_stderr: bool = True) -> str:
    try:
        completed = subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=False)
    except (OSError, UnicodeError) as exc:
        raise InspectionError(f"{label} failed: {exc}") from exc
    if completed.returncode:
        raise InspectionError(f"{label} exited {completed.returncode}")
    return completed.stdout + ("\n" + completed.stderr if include_stderr else "")


def read_docs(repo: Path) -> str:
    root = repo / "docs" / "features"
    if not root.is_dir() or root.parent.is_symlink() or root.is_symlink():
        return ""
    try:
        return "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(root.glob("*.md"))
            if not path.is_symlink() and path.is_file()
        )
    except (OSError, UnicodeError) as exc:
        raise InspectionError(f"could not read feature docs: {exc}") from exc


def compare(
    live: set[str], claimed: set[str], status: Status, kind: Kind, command: str = ""
) -> list[Finding]:
    names = live - claimed if status == "undocumented" else claimed - live
    return [Finding(status, kind, name, command) for name in sorted(names)]


def _resolve_roots(repo: Path, sidecar: Path | None) -> tuple[Path, Path]:
    here = Path(__file__).resolve()
    plugin = next((c for c in (here.parents[1] / "plugin", here.parent / "practice_builds_plugin") if (c / "hooks/builds_sidecar.py").is_file()), here.parents[1] / "plugin")
    if str(plugin) not in sys.path:
        sys.path.insert(0, str(plugin))
    from hooks.builds_sidecar import resolve_drift_roots
    from hooks.sidecar.errors import SidecarError

    try:
        return resolve_drift_roots(repo, sidecar)
    except SidecarError as exc:
        raise InspectionError(str(exc)) from exc


def inspect(options: Options) -> list[Finding]:
    if not options.repo.is_dir():
        raise InspectionError(f"{options.repo} is not a directory")
    app_root, sidecar_root = _resolve_roots(options.repo, options.sidecar)
    docs = read_docs(sidecar_root)
    documented_flags = parse_flags(docs)
    findings: list[Finding] = []
    for command in resolve_commands(app_root, options.commands):
        try:
            argv = shlex.split(command)
        except ValueError as exc:
            raise InspectionError(f"invalid command: {exc}") from exc
        if not argv:
            raise InspectionError("command is empty")
        help_text = run(app_root, [*argv, "--help"], f"{command} --help")
        marker, python_module = command_marker(argv)
        live_flags, live_subcommands = parse_flags(help_text), parse_subcommands(help_text)
        claimed_flags, claimed_subcommands = claimed_in_docs(docs, marker, python_module=python_module)
        findings.extend(compare(live_flags, documented_flags, "undocumented", "flag", command))
        findings.extend(compare(live_subcommands, claimed_subcommands, "undocumented", "subcommand", command))
        findings.extend(compare(live_flags, claimed_flags, "removed", "flag", command))
        findings.extend(compare(live_subcommands, claimed_subcommands, "removed", "subcommand", command))
    justfile = any((sidecar_root / name).is_file() for name in _JUSTFILES)
    recipes: set[str] = parse_just_list(run(sidecar_root, ["just", "--list", "--unsorted"], "just --list", False)) if justfile else set()
    documented = recipe_names(docs)
    findings.extend(compare(recipes, documented, "undocumented", "recipe"))
    findings.extend(compare(recipes, documented, "removed", "recipe"))
    return findings


def format_findings(findings: list[Finding]) -> str:
    ordered = sorted(
        findings,
        key=lambda item: (
            _STATUS_ORDER[item.status],
            _KIND_ORDER[item.kind],
            item.name,
            item.command,
        ),
    )
    return "".join(
        f"{item.status} {item.kind} {item.name}" + (f" ({item.command})" if item.command else "") + "\n"
        for item in ordered
    )


def main(argv: list[str] | None = None) -> int:
    try:
        options = parse_options(sys.argv[1:] if argv is None else argv)
        findings = inspect(options)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except InspectionError as exc:
        print(exc, file=sys.stderr)
        return 2
    sys.stdout.write(format_findings(findings))
    return 1 if options.strict and findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
