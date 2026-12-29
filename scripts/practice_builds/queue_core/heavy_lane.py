"""Host-wide single-holder heavy-check lane backed by flock."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .line import Line, wait_in_line
from .priority import effective_rank
from .processes import alive, descendants
from .state_files import (
    LineFiles,
    Ticket,
    drop_if_dead,
    get_int,
    get_num,
    get_str,
    load_json,
    lock_free,
    locked,
    path_held,
    write_json,
)

if TYPE_CHECKING:
    from pathlib import Path

    from .line import Patience
    from .state_files import JsonObj

HEAVY_LOCK = "heavy-check.lock"
HEAVY_JSON = "heavy-check.json"
HEAVY_RELEASE = "heavy-check.release.json"
HEAVY_TICKETS = "heavy-tickets"
HEAVY_LINE = LineFiles(HEAVY_TICKETS, "heavy-queue.lock", "heavy-seq")


def heavy_held(state: Path) -> JsonObj | None:
    if not path_held(state / HEAVY_LOCK):
        return None
    return load_json(state / HEAVY_JSON) or {}


def reentered_heavy(state: Path, keys: set[tuple[int, int]]) -> bool:
    record = heavy_held(state)
    if record is None or get_str(record, "mode") != "anchored":
        return False
    return (get_int(record, "anchor_pid", -1), get_int(record, "anchor_start", -1)) in keys


def new_heavy_ticket(state: Path, info: JsonObj) -> Ticket:
    return Ticket(state, info, HEAVY_LINE)


def live_heavy_tickets(state: Path) -> list[JsonObj]:
    tickets_dir = state / HEAVY_TICKETS
    if not tickets_dir.is_dir():
        return []
    found: list[JsonObj] = []
    for path in tickets_dir.glob("*.json"):
        stem = path.stem
        if not stem.isdigit() or drop_if_dead(path):
            continue
        data = load_json(path) or {}
        found.append({
            "seq": int(stem),
            "pid": get_int(data, "pid"),
            "rank": min(2, max(0, get_int(data, "rank", 1))),
            "arrived": get_num(data, "arrived", time.time()),
            "repo": get_str(data, "repo", "?"),
            "cls": get_str(data, "cls", "?"),
        })
    return found


def ordered_heavy_tickets(state: Path, now: float) -> list[JsonObj]:
    return sorted(
        live_heavy_tickets(state),
        key=lambda t: (effective_rank(get_int(t, "rank", 1), now - get_num(t, "arrived", now)), get_int(t, "seq")),
    )


@dataclass(frozen=True)
class HeavyTurn:
    """One waiter for the heavy lane, and the record it writes once it holds the lane."""

    state: Path
    ticket: Ticket
    record: JsonObj
    keys: set[tuple[int, int]]


def try_acquire_heavy(turn: HeavyTurn) -> int | str:
    """Take the lane if this ticket is first and the lane is free; otherwise return why not."""
    state, ticket = turn.state, turn.ticket
    ticket.waiters.mkdir(parents=True, exist_ok=True)
    with locked(state / HEAVY_LINE.lock):
        order = ordered_heavy_tickets(state, time.time())
        if all(get_int(t, "seq") != ticket.seq for t in order):
            ticket.publish()
            order = ordered_heavy_tickets(state, time.time())
        pos = next((i for i, t in enumerate(order) if get_int(t, "seq") == ticket.seq), 0)
        if pos > 0:
            return f"heavy lane position {pos + 1} of {len(order)}"
        fd = os.open(state / HEAVY_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
        if not lock_free(fd):
            os.close(fd)
            return "heavy lane held"
        turn.record["started"] = time.time()
        write_json(state / HEAVY_JSON, turn.record)
        ticket.remove()
        return fd


def wait_heavy(turn: HeavyTurn, patience: Patience) -> int | str | None:
    """Wait for the lane. Return its lock fd, "reentered" when the anchor got it meanwhile, or None on timeout."""
    line = Line(
        goal="heavy lane",
        reentered=lambda: reentered_heavy(turn.state, turn.keys),
        attempt=lambda: try_acquire_heavy(turn),
        won=lambda _fd: "heavy lane",
    )
    return wait_in_line(line, patience)


def write_heavy_holder(state: Path, record: JsonObj) -> None:
    write_json(state / HEAVY_JSON, record)


def cleanup_heavy_json(state: Path, holder_pid: int) -> None:
    path = state / HEAVY_JSON
    if get_int(load_json(path) or {}, "holder") == holder_pid:
        path.unlink(missing_ok=True)


def heavy_release_requested(state: Path, holder_pid: int, holder_start: int) -> bool:
    request = state / HEAVY_RELEASE
    data = load_json(request)
    if data is None or get_int(data, "holder") != holder_pid or get_int(data, "holder_start") != holder_start:
        return False
    request.unlink(missing_ok=True)
    return True


def release_heavy(
    state: Path,
    poll: float,
) -> int:
    with locked(state / HEAVY_LINE.lock):
        record = heavy_held(state)
        if record is None:
            print("build-queue: heavy lane is not held", file=sys.stderr)
            return 1
        holder, holder_start = get_int(record, "holder"), get_int(record, "holder_start", -1)
        if holder <= 0 or holder_start < 0 or not alive((holder, holder_start)):
            print("build-queue: heavy lane has no verified holder", file=sys.stderr)
            return 1
        anchor_pid, anchor_start = get_int(record, "anchor_pid", -1), get_int(record, "anchor_start", -1)
        if anchor_pid > 0 and alive((anchor_pid, anchor_start)) and descendants(anchor_pid, holder):
            print("build-queue: heavy lane holder is still active; refusing to cancel", file=sys.stderr)
            return 1
        write_json(state / HEAVY_RELEASE, {"holder": holder, "holder_start": holder_start})
    deadline = time.monotonic() + max(1.0, 4 * poll)
    while time.monotonic() < deadline:
        if heavy_held(state) is None:
            print("build-queue: released heavy lane")
            return 0
        time.sleep(min(0.05, poll))
    print("build-queue: holder for heavy lane did not release it", file=sys.stderr)
    return 1
