"""Decide what to say about a test or build command, from the project's justfile."""

from __future__ import annotations

import os
import re
import shlex
import shutil
from typing import TYPE_CHECKING

from .raw_commands import exe, raw_tool, strip_runner, targeted, tokens

if TYPE_CHECKING:
    from pathlib import Path

    from .sidecar.justfiles import JustTarget

MAPPING = re.compile(r"^# agent-practice-builds: pytest[ \t]*\n(?:[ \t]*\[[^\n]*\][ \t]*\n)*([A-Za-z_][\w-]*)[ \t]+\*\w+[ \t]*:", re.MULTILINE)
GATE = re.compile(r"(?m)^(test|ci|check)(?:[ \t][^:\n]*)?:")
SHELL, COMPOUND, HELP = "\n\r;&|<>()`$*?[]#~\\", "\n\r;&|<>()`", {"-h", "--help", "--version"}


def _just_target(cwd: Path, walk: bool = False) -> JustTarget | None:
    # Imported on use: most commands need no justfile, and this hook runs before every one.
    from .sidecar.justfiles import just_target

    return just_target(cwd, walk)


def reminder(command: str, cwd: Path) -> str | None:
    """Point a plain pytest command at the project's own pytest recipe, when it marks exactly one."""
    args = [] if any(char in command for char in SHELL) else strip_runner(shlex.split(command))
    if args[:1] != ["pytest"] or HELP.intersection(args):
        return None
    target = _just_target(cwd)
    recipes = MAPPING.findall(target.text) if target is not None else []
    return target.reminder_message(recipes[0], args[1:]) if target is not None and len(recipes) == 1 else None


def guard(command: str, cwd: Path) -> str | None:
    """Return why a raw suite or build command is refused, or None to let it run."""
    if os.environ.get("AGENT_PRACTICE_BUILDS_ALLOW_RAW_TEST") == "1" or any(char in command for char in COMPOUND):
        return None
    args = tokens(command)
    if not args or exe(args[0]) in {"wait-for-cpu", "just"} or HELP.intersection(args):
        return None
    found = raw_tool(args)
    if found is None:
        return None
    target = _just_target(cwd, True)
    if target is not None:
        return target.gate_redirect() if GATE.search(target.text) else None
    return "Prefix this suite with wait-for-cpu." if shutil.which("wait-for-cpu") and not targeted(*found) else None
