"""Wait in a line, telling the caller what it waits for, until its turn or its time limit."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, TypeVar

from .settings import fmt_secs

if TYPE_CHECKING:
    from collections.abc import Callable

NOTICE_SECONDS = 60.0

Won = TypeVar("Won")


@dataclass(frozen=True)
class Patience:
    """How often to try, and when to give up."""

    poll: float
    fail_on_timeout: bool
    max_wait: float


@dataclass(frozen=True)
class Line(Generic[Won]):
    """What a waiter tries for: attempt returns the prize, or the reason to keep waiting."""

    goal: str
    reentered: Callable[[], bool]
    attempt: Callable[[], Won | str]
    won: Callable[[Won], str]


def wait_in_line(line: Line[Won], patience: Patience) -> Won | str | None:
    """Return the prize, "reentered" when an ancestor already holds one, or None on timeout."""
    started = time.monotonic()
    last_notice: float | None = None
    while True:
        if line.reentered():
            return "reentered"
        outcome = line.attempt()
        if not isinstance(outcome, str):
            if last_notice is not None:
                print(f"wait-for-cpu: got {line.won(outcome)} after {fmt_secs(time.monotonic() - started)}", file=sys.stderr)
            return outcome
        waited = time.monotonic() - started
        if patience.fail_on_timeout and waited >= patience.max_wait:
            print(f"wait-for-cpu: max-wait {patience.max_wait:g}s reached ({outcome}); aborting", file=sys.stderr)
            return None
        if last_notice is None or time.monotonic() - last_notice >= NOTICE_SECONDS:
            print(f"wait-for-cpu: waiting {fmt_secs(waited)} for {line.goal}: {outcome}; see build-queue status", file=sys.stderr)
            last_notice = time.monotonic()
        time.sleep(patience.poll)
