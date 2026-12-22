"""Host-wide single-holder heavy-check lane backed by flock."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import sys
import time
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path

JsonObj = dict[str, object]
RANK_NAMES = ("high", "normal", "low")
HEAVY_LOCK = "heavy-check.lock"
HEAVY_JSON = "heavy-check.json"
HEAVY_RELEASE = "heavy-check.release.json"
HEAVY_QUEUE_LOCK = "heavy-queue.lock"
HEAVY_SEQ = "heavy-seq"
HEAVY_TICKETS = "heavy-tickets"


def as_obj(raw: object) -> JsonObj | None:
    if not isinstance(raw, dict):
        return None
    return {str(k): v for k, v in cast("dict[object, object]", raw).items()}


def load_json(path: Path) -> JsonObj | None:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return as_obj(raw)


def write_json(path: Path, data: Mapping[str, object]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def get_num(data: Mapping[str, object], key: str, default: float = 0.0) -> float:
    value = data.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def get_int(data: Mapping[str, object], key: str, default: int = 0) -> int:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def get_str(data: Mapping[str, object], key: str, default: str = "") -> str:
    value = data.get(key)
    return value if isinstance(value, str) else default


def lock_free(fd: int) -> bool:
    """Try a non-blocking exclusive flock; True means it was taken (and is still held by fd)."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def path_held(path: Path) -> bool:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        return not lock_free(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def locked(path: Path) -> Generator[None]:
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def drop_if_dead(path: Path) -> bool:
    """Remove a ticket whose owner no longer holds its lock; return True when it was dead."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return True
    try:
        if not lock_free(fd):
            return False
        with contextlib.suppress(OSError):
            if os.fstat(fd).st_ino == path.stat().st_ino:
                path.unlink()
        return True
    finally:
        os.close(fd)


def heavy_held(state: Path) -> JsonObj | None:
    if not path_held(state / HEAVY_LOCK):
        return None
    return load_json(state / HEAVY_JSON) or {}


def reentered_heavy(state: Path, keys: set[tuple[int, int]]) -> bool:
    record = heavy_held(state)
    if record is None or get_str(record, "mode") != "anchored":
        return False
    return (get_int(record, "anchor_pid", -1), get_int(record, "anchor_start", -1)) in keys


class Ticket:
    """A waiter's place in line: <dir_name>/<seq>.json, flocked by its owner while waiting."""

    def __init__(self, state: Path, info: JsonObj, dir_name: str = "waiters", lock_name: str = "queue.lock", seq_name: str = "seq") -> None:
        self.waiters: Path = state / dir_name
        self.waiters.mkdir(parents=True, exist_ok=True)
        self.info: JsonObj = info
        self.fd: int = -1
        with locked(state / lock_name):
            seq_path = state / seq_name
            try:
                last = int(seq_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                last = 0
            existing = [int(p.stem) for p in self.waiters.glob("*.json") if p.stem.isdigit()]
            self.seq: int = max([last, *existing]) + 1
            seq_path.write_text(str(self.seq), encoding="utf-8")
            self.path: Path = self.waiters / f"{self.seq}.json"
            self.publish()

    def publish(self) -> None:
        tmp = self.waiters / f".{self.seq}.tmp"
        fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, json.dumps({**self.info, "seq": self.seq}).encode())
        tmp.replace(self.path)
        if self.fd >= 0:
            os.close(self.fd)
        self.fd = fd

    def remove(self) -> None:
        if self.fd >= 0:
            self.path.unlink(missing_ok=True)
            os.close(self.fd)
            self.fd = -1


def new_heavy_ticket(state: Path, info: JsonObj) -> Ticket:
    return Ticket(state, info, HEAVY_TICKETS, HEAVY_QUEUE_LOCK, HEAVY_SEQ)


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


def ordered_heavy_tickets(state: Path, now: float, effective_rank: Callable[[int, float], int]) -> list[JsonObj]:
    return sorted(
        live_heavy_tickets(state),
        key=lambda t: (effective_rank(get_int(t, "rank", 1), now - get_num(t, "arrived", now)), get_int(t, "seq")),
    )


def try_acquire_heavy(state: Path, ticket: Ticket, record: JsonObj, effective_rank: Callable[[int, float], int]) -> int | str:
    ticket.waiters.mkdir(parents=True, exist_ok=True)
    with locked(state / HEAVY_QUEUE_LOCK):
        order = ordered_heavy_tickets(state, time.time(), effective_rank)
        if all(get_int(t, "seq") != ticket.seq for t in order):
            ticket.publish()
            order = ordered_heavy_tickets(state, time.time(), effective_rank)
        pos = next((i for i, t in enumerate(order) if get_int(t, "seq") == ticket.seq), 0)
        if pos > 0:
            return f"heavy lane position {pos + 1} of {len(order)}"
        fd = os.open(state / HEAVY_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
        if not lock_free(fd):
            os.close(fd)
            return "heavy lane held"
        record["started"] = time.time()
        write_json(state / HEAVY_JSON, record)
        ticket.remove()
        return fd


def wait_heavy(
    state: Path,
    ticket: Ticket,
    record: JsonObj,
    keys: set[tuple[int, int]],
    poll: float,
    fail_on_timeout: bool,
    max_wait: float,
    effective_rank: Callable[[int, float], int],
    fmt_secs: Callable[[float], str],
    notice_seconds: float = 60.0,
) -> int | str | None:
    started = time.monotonic()
    last_notice: float | None = None
    while True:
        if reentered_heavy(state, keys):
            return "reentered"
        outcome = try_acquire_heavy(state, ticket, record, effective_rank)
        if isinstance(outcome, int):
            if last_notice is not None:
                print(f"wait-for-cpu: got heavy lane after {fmt_secs(time.monotonic() - started)}", file=sys.stderr)
            return outcome
        waited = time.monotonic() - started
        if fail_on_timeout and waited >= max_wait:
            print(f"wait-for-cpu: max-wait {max_wait:g}s reached ({outcome}); aborting", file=sys.stderr)
            return None
        if last_notice is None or time.monotonic() - last_notice >= notice_seconds:
            print(f"wait-for-cpu: waiting {fmt_secs(waited)} for heavy lane: {outcome}; see build-queue status", file=sys.stderr)
            last_notice = time.monotonic()
        time.sleep(poll)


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
    alive_fn: Callable[[tuple[int, int]], bool],
    descendants_fn: Callable[[int, int], list[int]],
) -> int:
    with locked(state / HEAVY_QUEUE_LOCK):
        record = heavy_held(state)
        if record is None:
            print("build-queue: heavy lane is not held", file=sys.stderr)
            return 1
        holder, holder_start = get_int(record, "holder"), get_int(record, "holder_start", -1)
        if holder <= 0 or holder_start < 0 or not alive_fn((holder, holder_start)):
            print("build-queue: heavy lane has no verified holder", file=sys.stderr)
            return 1
        anchor_pid, anchor_start = get_int(record, "anchor_pid", -1), get_int(record, "anchor_start", -1)
        if anchor_pid > 0 and alive_fn((anchor_pid, anchor_start)) and descendants_fn(anchor_pid, holder):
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


def heavy_status_data(state: Path, now: float, effective_rank: Callable[[int, float], int]) -> JsonObj:
    record = heavy_held(state)
    held_info: JsonObj | None = None
    if record is not None:
        held_info = {
            "mode": get_str(record, "mode", "unknown"),
            "holder_pid": get_int(record, "holder"),
            "anchor_pid": get_int(record, "anchor_pid") or None,
            "repo": get_str(record, "repo", "?"),
            "cls": get_str(record, "cls", "?"),
            "held_seconds": round(now - get_num(record, "started", now), 1),
        }
    waiting: list[JsonObj] = [
        {
            "position": i + 1,
            "seq": get_int(t, "seq"),
            "pid": get_int(t, "pid"),
            "repo": get_str(t, "repo", "?"),
            "cls": get_str(t, "cls", "?"),
            "priority": RANK_NAMES[get_int(t, "rank", 1)],
            "effective_priority": RANK_NAMES[effective_rank(get_int(t, "rank", 1), now - get_num(t, "arrived", now))],
            "waited_seconds": round(now - get_num(t, "arrived", now), 1),
        }
        for i, t in enumerate(ordered_heavy_tickets(state, now, effective_rank))
    ]
    return {"held": held_info, "waiting": waiting}


def format_heavy_status(heavy: Mapping[str, object], fmt_secs: Callable[[float], str]) -> Sequence[str]:
    lines: list[str] = []
    held = heavy.get("held")
    if isinstance(held, dict):
        h = cast("JsonObj", held)
        owner = f"anchor {h['anchor_pid']}" if h.get("mode") == "anchored" else get_str(h, "mode", "unknown")
        lines.append(f"  heavy-lane: {h['repo']} {h['cls']}, held {fmt_secs(get_num(h, 'held_seconds'))}, holder {h['holder_pid']}, {owner}")
    waiting = heavy.get("waiting")
    if isinstance(waiting, list):
        for raw in cast("list[object]", waiting):
            if isinstance(raw, dict):
                w = cast("JsonObj", raw)
                lines.append(f"  heavy-waiting {w['position']}: {w['repo']} {w['cls']} ({w['priority']}, now {w['effective_priority']}), pid {w['pid']}, waited {fmt_secs(get_num(w, 'waited_seconds'))}")
    return lines
