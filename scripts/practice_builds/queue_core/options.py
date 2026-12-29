"""Parse wait-for-cpu and build-queue options."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

USAGE = """Usage: wait-for-cpu [OPTIONS] [--] [COMMAND [ARG...]]

Wait for a slot in the host-wide build queue. Jobs start in order of priority,
then arrival, and only when MemAvailable covers the job's estimated peak. With
COMMAND, run it in the slot and exit with its status. Without COMMAND, the slot
stays held while the calling just run or shell runs (see build-queue status).

Options:
  --lane LANE        Queue lane: normal (default) or heavy (single-holder host lock)
  --heavy            Short alias for --lane heavy
  --threshold PCT    Also wait until the 1-minute load average is below PCT% of the cores
  --max-wait SEC     With --fail-on-timeout, give up after SEC seconds (default: 300)
  --fail-on-timeout  Exit 124 without running anything when --max-wait expires
  --window SEC       Accepted for old recipes and ignored
  --poll SEC         Accepted for old recipes and ignored
  --no-queue         Run at once without taking a slot
  --release TARGET   Release a held slot (number) or heavy lane (heavy) after verifying holder
  --status           Print who holds and who waits, then exit (add --json for JSON)
  -h, --help         Show this help text and exit
"""


class UsageError(Exception):
    """A flag or its value is invalid."""


@dataclass
class Options:
    lane: str = "normal"
    threshold: float | None = None
    max_wait: float = 300.0
    fail_on_timeout: bool = False
    no_queue: bool = False
    status: bool = False
    json: bool = False
    release_slot: int | None = None
    release_heavy: bool = False
    command: tuple[str, ...] = ()


def parse_number(flag: str, value: str, low: float, high: float | None, strict: bool) -> float:
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?|\.[0-9]+", value):
        raise UsageError(f"{flag} must be a number: {value}")
    number = float(value)
    if (number <= low if strict else number < low) or (high is not None and number > high):
        raise UsageError(f"{flag} is out of range: {value}")
    return number


def _pop_value(flag: str, eq: str, inline: str, args: list[str], label: str = "a value") -> str:
    if eq:
        return inline
    if not args:
        raise UsageError(f"option {flag} requires {label}")
    return args.pop(0)


def _apply_value_flag(opts: Options, flag: str, value: str) -> None:
    limits = {"--threshold": (0.0, 100.0, False), "--window": (0.0, None, True), "--poll": (0.0, None, True), "--max-wait": (0.0, None, False)}
    if flag in limits:
        number = parse_number(flag, value, *limits[flag])
        if flag == "--threshold":
            opts.threshold = number
        elif flag == "--max-wait":
            opts.max_wait = number
    elif flag == "--lane":
        if value not in {"normal", "heavy"}:
            raise UsageError(f"unknown lane: {value}")
        opts.lane = value
    elif flag == "--release":
        if value == "heavy":
            opts.release_heavy = True
        elif value.isdigit():
            opts.release_slot = int(value)
        else:
            raise UsageError(f"--release must be a slot number or heavy: {value}")


def parse_args(argv: Sequence[str]) -> Options | None:
    opts = Options()
    value_flags = {"--threshold", "--window", "--poll", "--max-wait", "--lane", "--release"}
    args = list(argv)
    while args:
        arg = args.pop(0)
        flag, eq, inline = arg.partition("=")
        if arg in {"-h", "--help"}:
            print(USAGE, end="")
            return None
        if flag in value_flags:
            _apply_value_flag(opts, flag, _pop_value(flag, eq, inline, args))
        elif arg == "--heavy":
            opts.lane = "heavy"
        elif arg in {"--fail-on-timeout", "--no-queue", "--status", "--json"}:
            setattr(opts, arg[2:].replace("-", "_"), True)
        elif arg == "--":
            opts.command = tuple(args)
            break
        elif arg.startswith("-"):
            raise UsageError(f"unknown option: {arg}")
        else:
            opts.command = (arg, *args)
            break
    return opts
