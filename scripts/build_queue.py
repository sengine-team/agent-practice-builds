#!/usr/bin/env python3
"""Run heavy build commands through a host-wide queue of N flock slots.

`wait-for-cpu` and `build-queue` are thin shell entries for this module. A slot
is held exactly while a process holds an exclusive flock on `slot-K.lock`, so a
dead holder frees its slot with no cleanup. Waiters take tickets and start in
order of aged priority, then arrival, and only when RAM covers their estimate.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

if __package__:
    from .practice_builds.queue_core.heavy_lane import release_heavy
    from .practice_builds.queue_core.jobs import finish_call, queue_and_run
    from .practice_builds.queue_core.options import USAGE, UsageError, parse_args
    from .practice_builds.queue_core.processes import ancestors, read_proc
    from .practice_builds.queue_core.settings import (
        LoadUnreadableError,
        QueueUnavailableError,
        load_settings,
    )
    from .practice_builds.queue_core.slots import release_slot
    from .practice_builds.queue_core.status import print_status
else:
    from practice_builds.queue_core.heavy_lane import release_heavy
    from practice_builds.queue_core.jobs import finish_call, queue_and_run
    from practice_builds.queue_core.options import USAGE, UsageError, parse_args
    from practice_builds.queue_core.processes import ancestors, read_proc
    from practice_builds.queue_core.settings import (
        LoadUnreadableError,
        QueueUnavailableError,
        load_settings,
    )
    from practice_builds.queue_core.slots import release_slot
    from practice_builds.queue_core.status import print_status

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .practice_builds.queue_core.options import Options
    from .practice_builds.queue_core.processes import Proc
    from .practice_builds.queue_core.settings import Settings


def release(settings: Settings, opts: Options) -> int:
    heavy = opts.release_heavy or opts.release_slot is None
    try:
        settings.state.mkdir(parents=True, exist_ok=True)
        if opts.release_slot is None or heavy:
            return release_heavy(settings.state, settings.poll)
        return release_slot(settings, opts.release_slot)
    except OSError as exc:
        target = "heavy lane" if heavy else f"slot {opts.release_slot}"
        print(f"build-queue: cannot release {target} ({exc})", file=sys.stderr)
        return 1


def find_caller(settings: Settings) -> tuple[Proc, list[Proc]]:
    """Return this process and its ancestors, or fail when the state folder or /proc cannot be used."""
    settings.state.mkdir(parents=True, exist_ok=True)
    if not os.access(settings.state, os.W_OK | os.X_OK):
        raise QueueUnavailableError(f"{settings.state} is not writable")
    me = read_proc(os.getpid())
    if me is None:
        raise QueueUnavailableError("/proc does not show this process")
    return me, ancestors(me.pid)


def wait_and_run(settings: Settings, opts: Options) -> int:
    try:
        me, chain = find_caller(settings)
    except (OSError, QueueUnavailableError) as exc:
        print(f"wait-for-cpu: build queue unavailable ({exc}); running unqueued", file=sys.stderr)
        return finish_call(opts.command)
    try:
        return queue_and_run(settings, opts, me, chain)
    except OSError as exc:
        print(f"wait-for-cpu: build queue failed ({exc}); not running anything", file=sys.stderr)
        return 1


def cmd_wait(opts: Options) -> int:
    settings = load_settings()
    if opts.status:
        return print_status(settings, opts.json)
    if opts.release_heavy or opts.release_slot is not None:
        return release(settings, opts)
    if opts.no_queue:
        return finish_call(opts.command)
    return wait_and_run(settings, opts)


def parse_command(args: list[str]) -> Options | None:
    """Read `wait`, `status` or `release` and its options; None means that help was printed."""
    mode = args.pop(0) if args and args[0] in {"wait", "status", "release"} else "wait"
    if mode == "release" and (not args or not args[0].startswith("-")):
        args.insert(0, "--release")
    opts = parse_args(args)
    if opts is not None and mode == "status":
        opts.status = True
    if opts is not None and mode == "release" and opts.release_slot is None and opts.lane == "heavy":
        opts.release_heavy = True
    return opts


def main(argv: Sequence[str] | None = None) -> int:
    try:
        opts = parse_command(list(sys.argv[1:] if argv is None else argv))
    except UsageError as exc:
        print(f"wait-for-cpu: {exc}", file=sys.stderr)
        print(USAGE, end="", file=sys.stderr)
        return 2
    if opts is None:
        return 0
    try:
        return cmd_wait(opts)
    except LoadUnreadableError as exc:
        print(f"wait-for-cpu: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
