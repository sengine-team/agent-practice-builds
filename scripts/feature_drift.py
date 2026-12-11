"""Compare a repository's CLI help and just recipes with docs/features."""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any, Literal

    Kind = Literal["flag", "subcommand", "recipe"]
    Status = Literal["undocumented", "removed"]

_LONG_FLAG = re.compile(r"(?<![\w-])(--[A-Za-z0-9][A-Za-z0-9-]*)")
_SHORT_FLAG = re.compile(r"(?<![\w-])(-[A-Za-z])(?![\w-])")
_FLAG_TOKEN = re.compile(r"--[A-Za-z0-9][A-Za-z0-9-]*|-[A-Za-z]")
_RECIPE = re.compile(r"(?<![\w.-])just[ \t]+([A-Za-z_][A-Za-z0-9_-]*)")
_TOKEN = re.compile(r"--[A-Za-z0-9][A-Za-z0-9-]*|-[A-Za-z]|(?:\./|\.\./)*[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_USAGE = re.compile(r"usage:", re.IGNORECASE)
_COMMANDS_HEADING = re.compile(r"^(?:commands|subcommands)\s*:?\s*$", re.IGNORECASE)
_COMMAND_LINE = re.compile(r"^ {2,4}([A-Za-z][A-Za-z0-9_-]*)(?:  |\s*$)")
_JUSTFILES = ("justfile", "Justfile", ".justfile")
_KIND_ORDER = {"flag": 0, "subcommand": 1, "recipe": 2}
_STATUS_ORDER = {"undocumented": 0, "removed": 1}


class InspectionError(Exception):
    """The repository's public surface could not be read."""


@dataclass(frozen=True, slots=True)
class Options:
    repo: Path
    commands: tuple[str, ...]
    strict: bool


@dataclass(frozen=True, slots=True)
class Finding:
    status: Status
    kind: Kind
    name: str
    command: str


@dataclass(frozen=True, slots=True)
class Surface:
    flags: set[str]
    subcommands: set[str]


@dataclass(frozen=True, slots=True)
class CommandDrift:
    live: Surface
    documented_flags: set[str]
    claimed: Surface


def append_action(commands: list[str]) -> type[argparse.Action]:
    class AppendCommand(argparse.Action):
        @override
        def __call__(
            self,
            parser: argparse.ArgumentParser,
            namespace: argparse.Namespace,
            values: str | Sequence[Any] | None,
            option_string: str | None = None,
        ) -> None:
            if isinstance(values, str):
                commands.append(values)
                setattr(namespace, self.dest, tuple(commands))

    return AppendCommand


def build_parser(commands: list[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="feature_drift",
        description="Compare CLI --help surfaces and just recipes with docs/features.",
    )
    parser.add_argument("repo", type=Path, help="repository to inspect")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when a public surface is undocumented or removed",
    )
    parser.add_argument(
        "--command",
        action=append_action(commands),
        metavar="COMMAND",
        help="command prefix to run with --help, relative to the repository. Repeat for more than one command. Defaults to ./install.sh when that file exists.",
    )
    return parser


def parse_options(argv: list[str]) -> Options:
    commands: list[str] = []
    namespace = build_parser(commands).parse_args(argv)
    repo = namespace.repo
    strict = namespace.strict
    if not isinstance(repo, Path) or not isinstance(strict, bool):
        raise InspectionError("could not read arguments")
    return Options(repo=repo, commands=tuple(commands), strict=strict)


def resolve_commands(repo: Path, commands: tuple[str, ...]) -> tuple[str, ...]:
    if commands:
        return commands
    if (repo / "install.sh").is_file():
        return ("./install.sh",)
    return ()


def command_markers(command: str) -> tuple[str, ...]:
    argv = shlex.split(command)
    chosen = argv[0] if argv else command
    for token in argv:
        if "/" in token or token.endswith((".sh", ".py")):
            chosen = token
            break
    name = Path(chosen).name
    ordered = [chosen, name, "./" + name]
    markers: list[str] = []
    for marker in ordered:
        if marker and marker not in markers:
            markers.append(marker)
    return tuple(markers)


def run_help(repo: Path, command: str) -> str:
    argv = shlex.split(command)
    if not argv:
        raise InspectionError("command is empty")
    try:
        completed = subprocess.run([*argv, "--help"], cwd=repo, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise InspectionError(f"{command} --help failed: {exc}") from exc
    if completed.returncode != 0:
        raise InspectionError(f"{command} --help exited {completed.returncode}")
    return completed.stdout + completed.stderr


def justfile_exists(repo: Path) -> bool:
    return any((repo / name).is_file() for name in _JUSTFILES)


def run_just_list(repo: Path) -> str:
    if not justfile_exists(repo):
        return ""
    try:
        completed = subprocess.run(
            ["just", "--list", "--unsorted"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise InspectionError(f"just --list failed: {exc}") from exc
    if completed.returncode != 0:
        raise InspectionError(f"just --list exited {completed.returncode}")
    return completed.stdout


def parse_flags(text: str) -> set[str]:
    return set(_LONG_FLAG.findall(text)) | set(_SHORT_FLAG.findall(text))


def subcommands_from_usage(text: str) -> set[str]:
    found: set[str] = set()
    for line in text.splitlines():
        if _USAGE.search(line) is None:
            continue
        visible = re.sub(r"\[[^\[\]]*\]", " ", line)
        for group in re.findall(r"\{([^{}]+)\}", visible):
            parts = [part.strip() for part in group.split(",")]
            if parts and all(_IDENT.fullmatch(part) for part in parts):
                found.update(parts)
    return found


def subcommands_from_section(text: str) -> set[str]:
    found: set[str] = set()
    in_section = False
    for line in text.splitlines():
        if _COMMANDS_HEADING.fullmatch(line.strip()):
            in_section = True
            continue
        if not in_section:
            continue
        if not line.startswith(" "):
            in_section = False
            continue
        match = _COMMAND_LINE.match(line)
        if match is not None:
            found.add(match.group(1))
    return found


def parse_subcommands(text: str) -> set[str]:
    return subcommands_from_usage(text) | subcommands_from_section(text)


def parse_just_list(text: str) -> set[str]:
    names: set[str] = set()
    for line in text.splitlines():
        if not line.startswith((" ", "\t")):
            continue
        token = line.split()[0]
        if _IDENT.fullmatch(token):
            names.add(token)
    return names


def read_docs(repo: Path) -> str:
    root = repo / "docs" / "features"
    if not root.is_dir():
        return ""
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(root.glob("*.md")))


def _mentions(token: str, markers: Sequence[str]) -> bool:
    if token in markers:
        return True
    for marker in markers:
        name = Path(marker).name
        if token == name or token.endswith("/" + name):
            return True
    return False


def claimed_on_line(tokens: Sequence[str], markers: Sequence[str]) -> tuple[set[str], set[str]]:
    flags: set[str] = set()
    subcommands: set[str] = set()
    if not any(_mentions(token, markers) for token in tokens):
        return flags, subcommands
    for index, token in enumerate(tokens):
        if not _mentions(token, markers) or index + 1 == len(tokens):
            continue
        nxt = tokens[index + 1]
        if _IDENT.fullmatch(nxt):
            subcommands.add(nxt)
    flags.update(token for token in tokens if _FLAG_TOKEN.fullmatch(token))
    return flags, subcommands


def claimed_in_docs(docs: str, markers: Sequence[str]) -> tuple[set[str], set[str]]:
    flags: set[str] = set()
    subcommands: set[str] = set()
    for line in docs.splitlines():
        line_flags, line_subs = claimed_on_line(_TOKEN.findall(line), markers)
        flags.update(line_flags)
        subcommands.update(line_subs)
    return flags, subcommands


def compare_command(drift: CommandDrift, command: str) -> list[Finding]:
    live = drift.live
    claimed = drift.claimed
    findings = [Finding("undocumented", "flag", name, command) for name in sorted(live.flags - drift.documented_flags)]
    findings.extend(
        Finding("undocumented", "subcommand", name, command) for name in sorted(live.subcommands - claimed.subcommands)
    )
    findings.extend(Finding("removed", "flag", name, command) for name in sorted(claimed.flags - live.flags))
    findings.extend(Finding("removed", "subcommand", name, command) for name in sorted(claimed.subcommands - live.subcommands))
    return findings


def recipe_findings(live: set[str], documented: set[str]) -> list[Finding]:
    findings = [Finding("undocumented", "recipe", name, "") for name in sorted(live - documented)]
    findings.extend(Finding("removed", "recipe", name, "") for name in sorted(documented - live))
    return findings


def format_findings(findings: list[Finding]) -> str:
    ordered = sorted(
        findings,
        key=lambda item: (_STATUS_ORDER[item.status], _KIND_ORDER[item.kind], item.name, item.command),
    )
    lines = [f"{item.status} {item.kind} {item.name}" + (f" ({item.command})" if item.command else "") for item in ordered]
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def inspect(options: Options) -> list[Finding]:
    repo = options.repo
    if not repo.is_dir():
        raise InspectionError(f"{repo} is not a directory")
    docs = read_docs(repo)
    doc_flags = parse_flags(docs)
    findings: list[Finding] = []
    for command in resolve_commands(repo, options.commands):
        help_text = run_help(repo, command)
        claimed_flags, claimed_subs = claimed_in_docs(docs, command_markers(command))
        findings.extend(
            compare_command(
                CommandDrift(
                    Surface(parse_flags(help_text), parse_subcommands(help_text)),
                    doc_flags,
                    Surface(claimed_flags, claimed_subs),
                ),
                command,
            )
        )
    findings.extend(recipe_findings(parse_just_list(run_just_list(repo)), set(_RECIPE.findall(docs))))
    return findings


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        options = parse_options(args)
    except SystemExit as exc:
        code = exc.code
        if code is None or code == 0:
            return 0
        if isinstance(code, int):
            return code
        return 2
    try:
        findings = inspect(options)
    except InspectionError as exc:
        print(exc, file=sys.stderr)
        return 2
    text = format_findings(findings)
    if text:
        sys.stdout.write(text)
    if options.strict and findings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
