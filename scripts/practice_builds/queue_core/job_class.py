"""Name the class of work a command line runs, such as a just recipe."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

JUST_VALUE_OPTIONS = frozenset({"-f", "--justfile", "-d", "--working-directory", "--dotenv-filename", "--dotenv-path", "-E", "--shell", "--shell-arg", "--color", "--command-color", "--chooser", "--tempdir", "--timestamp-format", "--list-heading", "--list-prefix"})
SEPARATOR_RE = re.compile(r"&&|\|\||[;&|\n]")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PREFIX_WORDS = frozenset({"exec", "time", "env", "nice", "ionice", "nohup", "command", "builtin"})
BUILTINS = frozenset({"cd", "exit", "true", "false", ":", "export", "set", "unset", "test", "[", "[[", "echo", "printf", "wait", "pushd", "popd", "source", ".", "shift", "return", "trap", "umask", "then", "else", "do", "fi", "done", "esac", "}"})
WAIT_RE = re.compile(r"(?<![\w-])wait-for-cpu(?![\w-])")


def after_wait(text: str) -> str:
    matches = list(WAIT_RE.finditer(text))
    return text[matches[-1].end() :] if matches else ""


def just_recipe(argv: Sequence[str]) -> str:
    skip = False
    for arg in argv[1:]:
        if skip:
            skip = False
        elif arg in JUST_VALUE_OPTIONS:
            skip = True
        elif arg == "--set":
            continue
        elif not arg.startswith("-") and "=" not in arg:
            return arg
    return "default"


def command_words(words: Sequence[str]) -> list[str]:
    """Drop quotes, leading VAR=value assignments and wrappers such as `env` or `time`."""
    cleaned = [w.strip("()'\"") for w in words]
    cleaned = [w for w in cleaned if w]
    while cleaned and (ASSIGN_RE.match(cleaned[0]) or Path(cleaned[0]).name in PREFIX_WORDS):
        cleaned.pop(0)
    return cleaned


def class_after_wait(text: str) -> str:
    """The class of the first real command after wait-for-cpu, skipping builtins such as `cd` or `exit`."""
    for segment in SEPARATOR_RE.split(after_wait(text))[1:]:
        words = command_words(segment.split())
        if words and words[0] not in BUILTINS:
            return command_class(words)
    return "build"


def command_class(words: Sequence[str]) -> str:
    words = command_words(words)
    if not words:
        return "build"
    first = Path(words[0]).name
    if first == "just":
        return just_recipe(words)
    if first in {"uv", "poetry"} and len(words) > 2 and words[1] == "run":
        return command_class([w for w in words[2:] if not w.startswith("-")])
    return first or "build"
