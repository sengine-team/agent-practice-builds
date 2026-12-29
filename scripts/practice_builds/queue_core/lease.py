"""Hand a slot's locks to a detached holder process."""

from __future__ import annotations

import contextlib
import os
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .heavy_lane import write_heavy_holder
from .holder import Holder
from .processes import read_proc
from .state_files import write_json

if TYPE_CHECKING:
    from typing import NoReturn

    from .settings import Settings
    from .state_files import JsonObj


@dataclass(frozen=True)
class HeavyLease:
    """The heavy lane's lock and record, held together with a slot."""

    lock_fd: int
    record: JsonObj


@dataclass(frozen=True)
class Lease:
    """A slot's lock and record, and the heavy lane when the job also holds it."""

    slot: int
    lock_fd: int
    record: JsonObj
    heavy: HeavyLease | None = None

    def lock_fds(self) -> list[int]:
        return [self.lock_fd] if self.heavy is None else sorted((self.lock_fd, self.heavy.lock_fd))


def spawn_holder(settings: Settings, lease: Lease) -> None:
    """Fork the holder and close this process's copies of the lease's locks."""
    sys.stdout.flush()
    sys.stderr.flush()
    if os.fork() == 0:
        detach_and_hold(settings, lease)
    for fd in lease.lock_fds():
        os.close(fd)


def detach(keep: list[int]) -> None:
    """Leave the caller's session and close every inherited file except the locks to keep."""
    os.setsid()
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    first = 3
    for fd in keep:
        os.closerange(first, fd)
        first = fd + 1
    os.closerange(first, 65536)


def hold(settings: Settings, lease: Lease) -> None:
    """Record this process as the holder and hold the lease until it ends."""
    me = read_proc(os.getpid())
    if me is None:
        raise OSError("/proc does not show the holder")
    identity: JsonObj = {"holder": me.pid, "holder_start": me.start}
    lease.record.update(identity)
    write_json(settings.state / f"slot-{lease.slot}.json", lease.record)
    if lease.heavy is not None:
        lease.heavy.record.update(identity)
        write_heavy_holder(settings.state, lease.heavy.record)
    holder = Holder(settings, lease.slot, lease.record, heavy=lease.heavy is not None)
    try:
        holder.run()
    finally:
        holder.finish()


def log_failure(settings: Settings, slot: int) -> None:
    error = sys.exc_info()[1]
    with contextlib.suppress(OSError), (settings.state / "holder-errors.log").open("a", encoding="utf-8") as log:
        log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} holder {os.getpid()} slot {slot}: {error!r}\n")


def detach_and_hold(settings: Settings, lease: Lease) -> NoReturn:
    """Hold the lease in this forked child, then exit: it must never return into the caller's code."""
    finished = False
    try:
        detach(lease.lock_fds())
        hold(settings, lease)
        finished = True
    finally:
        if not finished:
            log_failure(settings, lease.slot)
        os._exit(0 if finished else 1)
