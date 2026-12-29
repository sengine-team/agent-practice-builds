"""Wait in line for a slot, in priority order and only when RAM covers the job."""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .line import Line, wait_in_line
from .priority import TicketInfo, queue_order
from .settings import cpu_gate_reason, meminfo_gib
from .slots import held_slots, reentered, try_acquire
from .state_files import (
    drop_if_dead,
    get_int,
    get_num,
    get_str,
    load_json,
    locked,
    path_held,
    write_json,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .line import Patience
    from .settings import Settings
    from .state_files import JsonObj, Ticket


def live_tickets(settings: Settings) -> list[TicketInfo]:
    found: list[TicketInfo] = []
    for path in (settings.state / "waiters").glob("*"):
        stem = path.name.removesuffix(".json")
        if not path.name.endswith(".json") or not stem.isdigit():
            with contextlib.suppress(OSError):
                if path.name.endswith(".tmp") and not path_held(path) and time.time() - path.stat().st_mtime > 60:
                    path.unlink(missing_ok=True)
            continue
        if drop_if_dead(path):
            continue
        data = load_json(path) or {}
        found.append(TicketInfo(int(stem), get_int(data, "pid"), min(2, max(0, get_int(data, "rank", 1))), get_num(data, "arrived", time.time()), get_str(data, "repo", "?"), get_str(data, "class", "?"), get_num(data, "estimate_gib")))
    return found


@dataclass(frozen=True)
class Turn:
    settings: Settings
    ticket: Ticket
    need: float
    threshold: float
    keys: set[tuple[int, int]]
    record: JsonObj


def ram_reason(settings: Settings, held: Sequence[tuple[int, JsonObj]], need: float) -> str | None:
    if not held:
        return None
    mem = meminfo_gib(settings.meminfo)
    if mem is None:
        return None
    growth = sum(max(0.0, get_num(d, "estimate_gib", settings.default_peak_gib) - get_num(d, "rss_gib")) for _, d in held)
    room = mem[0] - growth
    return None if room >= need else f"RAM: need {need:.1f} GiB, {room:.1f} GiB free after running jobs grow"


def try_start(turn: Turn) -> tuple[int, int] | str:
    """Under queue.lock, start the head ticket if it passes every check; otherwise return why not."""
    settings = turn.settings
    turn.ticket.waiters.mkdir(parents=True, exist_ok=True)
    with locked(settings.state / "queue.lock"):
        order = queue_order(live_tickets(settings), time.time())
        if all(t.seq != turn.ticket.seq for t in order):
            turn.ticket.publish()
            order = queue_order(live_tickets(settings), time.time())
        position = next((i for i, t in enumerate(order) if t.seq == turn.ticket.seq), 0)
        if position > 0:
            return f"position {position + 1} of {len(order)}"
        reason = cpu_gate_reason(settings, turn.threshold) or ram_reason(settings, held_slots(settings), turn.need)
        if reason is not None:
            return reason
        got = try_acquire(settings)
        if got is None:
            return f"all {settings.slots} slots held"
        now = time.time()
        turn.record["started"] = now
        if get_str(turn.record, "mode") == "claim":
            turn.record["claim_until"] = now + settings.claim_seconds
        write_json(settings.state / f"slot-{got[0]}.json", turn.record)
        turn.ticket.remove()
        return got


def wait_turn(turn: Turn, patience: Patience) -> tuple[int, int] | str | None:
    """Wait for a slot. Return (slot, lock fd), "reentered" when the anchor got a slot meanwhile, or None on timeout."""
    line = Line(
        goal="a build slot",
        reentered=lambda: reentered(turn.settings, turn.keys),
        attempt=lambda: try_start(turn),
        won=lambda got: f"build slot {got[0]}",
    )
    return wait_in_line(line, patience)
