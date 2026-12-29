"""Choose which process a held slot follows."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .job_class import (
    SEPARATOR_RE,
    after_wait,
    class_after_wait,
    command_class,
    just_recipe,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .processes import Proc

SHELLS = frozenset({"sh", "bash", "dash", "zsh", "ksh", "mksh", "ash", "busybox"})
TRAILING_RE = re.compile(r"^[\s;&|'\")}]*(?:fi|done|esac|\})?[\s;&|'\")}]*$")


@dataclass(frozen=True)
class Plan:
    mode: str  # "child", "anchored" or "bare"
    anchor: Proc | None
    claim_owner: Proc | None
    cls: str


def is_shell(proc: Proc) -> bool:
    return proc.name in SHELLS


def is_shell_option(arg: str) -> bool:
    return arg.startswith("--") or (arg.startswith(("-", "+")) and len(arg) > 1)


def takes_value(option: str) -> bool:
    return option in {"--rcfile", "--init-file"} if option.startswith("--") else option[-1] in "oO"


def shell_operand(proc: Proc) -> tuple[bool, str | None]:
    """Return (has -c, first operand) of a shell's argv, skipping option values such as `-euo pipefail`."""
    has_c, args = False, list(proc.argv[1:])
    while args:
        arg = args.pop(0)
        if arg == "--":
            return has_c, args[0] if args else None
        if not is_shell_option(arg):
            return has_c, arg
        has_c = has_c or (not arg.startswith("--") and "c" in arg[1:])
        if takes_value(arg) and args:
            args.pop(0)
    return has_c, None


def shell_command(proc: Proc) -> str | None:
    """Return the command text of a `sh -c TEXT` process, or None for other processes."""
    has_c, operand = shell_operand(proc) if is_shell(proc) else (False, None)
    return operand if has_c else None


def shell_script(proc: Proc) -> str | None:
    """Return the script a non-interactive shell runs, as in `bash build.sh`, or None."""
    has_c, operand = shell_operand(proc) if is_shell(proc) else (True, None)
    return None if has_c else operand


def is_interactive_shell(proc: Proc) -> bool:
    return is_shell(proc) and shell_operand(proc) == (False, None)


def runs_more(text: str) -> bool:
    rest = after_wait(text)
    parts = SEPARATOR_RE.split(rest, maxsplit=1)
    return len(parts) == 2 and not TRAILING_RE.match(parts[1])


def plan_anchor(me: Proc, chain: Sequence[Proc], command: Sequence[str]) -> Plan:
    if command:
        return Plan("child", me, None, command_class(command))
    just_anchor: Proc | None = None
    for proc in chain:
        if proc.name == "just":
            just_anchor = proc
        elif not is_shell(proc) or is_interactive_shell(proc):
            break
    if just_anchor is not None:
        return Plan("anchored", just_anchor, None, just_recipe(just_anchor.argv))
    return shell_plan(chain) if chain else Plan("bare", None, None, "build")


def shell_plan(chain: Sequence[Proc]) -> Plan:
    """Anchor to a script shell, or to a `sh -c` parent that runs more after wait-for-cpu; otherwise make a bare claim."""
    parent = chain[0]
    text = shell_command(parent)
    if text is not None and runs_more(text):
        return Plan("anchored", parent, None, class_after_wait(text))
    script = shell_script(parent)
    if script is not None:
        return Plan("anchored", parent, None, Path(script).name)
    if text is None:
        return Plan("bare", None, parent, "build")
    return Plan("bare", None, next((p for p in chain if not is_shell(p)), parent), "build")
