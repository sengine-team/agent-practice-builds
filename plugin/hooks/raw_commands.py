"""Recognise test and build commands that bypass a project's own recipes."""

from __future__ import annotations

import shlex
from pathlib import Path

TEST_RUNNERS = frozenset({"pytest", "vitest", "ctest", "shellspec"})
WHOLE_SUITE = frozenset({".", "./", "./...", "tests", "./tests", "test", "run"})
SOURCE_SUFFIXES = (".py", ".js", ".ts", ".tsx", ".go", ".rs")
SELECTING_OPTIONS = frozenset({"-run", "-bench", "-list", "-skip", "--test", "--bin", "--example", "--bench", "--package", "-p"})


def exe(token: str) -> str:
    return Path(token).name.removesuffix(".exe")


def strip_runner(args: list[str]) -> list[str]:
    """Drop launchers such as `uv run` or `python -m` in front of a test runner."""
    launched = False
    while args:
        name = exe(args[0])
        if name == "uv" and args[1:2] == ["run"]:
            args, launched = args[2:], True
        elif name in {"npx", "pnpm", "npm"} and len(args) > 1 and exe(args[1]) in TEST_RUNNERS:
            args, launched = args[1:], True
        elif name.startswith("python") and args[1:3] == ["-m", "pytest"]:
            args = args[2:]
        elif launched and args[0][:1] == "-":
            args = args[1:]
        else:
            break
    return args


def is_assignment(token: str) -> bool:
    return "=" in token and token.split("=", 1)[0].isidentifier()


def tokens(command: str) -> list[str]:
    """Split a command and drop its leading VAR=value assignments."""
    args = shlex.split(command)
    while args and is_assignment(args[0]):
        args.pop(0)
    return args


def is_raw(tool: str, tail: list[str]) -> bool:
    if tool == "cargo":
        return tail[:1] in (["test"], ["build"], ["clippy"])
    if tool in {"npm", "pnpm"}:
        return tail[:1] == ["test"] or tail[:2] == ["run", "test"]
    if tool == "go":
        return tail[:1] == ["test"]
    return tool in TEST_RUNNERS


def raw_tool(args: list[str]) -> tuple[str, list[str]] | None:
    """Return the tool and its arguments when the command runs a build or suite directly."""
    rest = strip_runner(args)
    if not rest:
        return None
    tool, tail = exe(rest[0]), rest[1:]
    return (tool, tail) if is_raw(tool, tail) else None


def names_package(previous: str, item: str) -> bool:
    """Whether a cargo or go argument selects part of the suite."""
    return previous in SELECTING_OPTIONS or ("/" in item and not previous.startswith("-"))


def names_test(item: str) -> bool:
    """Whether a script runner's argument is a path or a test ID."""
    return any(mark in item for mark in ("/", "\\", "::")) or item.endswith(SOURCE_SUFFIXES)


def suite_arguments(tool: str, tail: list[str]) -> list[str]:
    """The arguments after the subcommand that starts the suite."""
    if tool in {"cargo", "go"} or tail[:1] == ["test"]:
        return tail[1:]
    return tail[2:] if tail[:2] == ["run", "test"] else tail


def targeted(tool: str, tail: list[str]) -> bool:
    """Whether the command names some tests rather than the whole suite."""
    rest = suite_arguments(tool, tail)
    for previous, item in zip(["", *rest], rest, strict=False):
        if item.startswith("-") or item.rstrip("/") in WHOLE_SUITE:
            continue
        if names_package(previous, item) if tool in {"cargo", "go"} else names_test(item):
            return True
    return False
