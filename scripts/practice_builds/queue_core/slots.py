"""Take, inspect, hand over and release build slots."""

from __future__ import annotations

import contextlib
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .processes import read_proc
from .state_files import (
    get_int,
    get_str,
    load_json,
    lock_free,
    locked,
    path_held,
    write_json,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .processes import Proc
    from .settings import Settings
    from .state_files import JsonObj


def flock_inodes() -> set[int] | None:
    """Inodes with a granted flock, read from /proc/locks so that checking never takes a slot's lock.

    Only the inode is compared: btrfs reports a different device in /proc/locks than stat does.
    """
    try:
        text = Path("/proc/locks").read_text(encoding="utf-8")
    except OSError:
        return None
    found: set[int] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[1] == "FLOCK":
            with contextlib.suppress(ValueError, IndexError):
                found.add(int(parts[5].split(":")[2]))
    return found


def slot_paths(settings: Settings) -> list[tuple[int, Path]]:
    found = {int(m.group(1)): p for p in settings.state.glob("slot-*.lock") if (m := re.fullmatch(r"slot-(\d+)\.lock", p.name))}
    for k in range(settings.slots):
        found.setdefault(k, settings.state / f"slot-{k}.lock")
    return sorted(found.items())


def held_slots(settings: Settings) -> list[tuple[int, JsonObj]]:
    inodes = flock_inodes()
    held: list[tuple[int, JsonObj]] = []
    for k, path in slot_paths(settings):
        record = load_json(path.with_suffix(".json"))
        if inodes is None:
            is_held = path_held(path)
        else:
            try:
                is_held = path.stat().st_ino in inodes and record is not None and path_held(path)
            except OSError:
                is_held = False
        if is_held:
            held.append((k, record or {}))
    return held


def try_acquire(settings: Settings) -> tuple[int, int] | None:
    for k in range(settings.slots):
        fd = os.open(settings.state / f"slot-{k}.lock", os.O_RDWR | os.O_CREAT, 0o644)
        if lock_free(fd):
            return k, fd
        os.close(fd)
    return None


def anchor_key(data: Mapping[str, object], prefix: str) -> tuple[int, int]:
    return (get_int(data, f"{prefix}_pid", -1), get_int(data, f"{prefix}_start", -1))


def reentered(settings: Settings, keys: set[tuple[int, int]]) -> bool:
    return any(get_str(data, "mode") == "anchored" and anchor_key(data, "anchor") in keys for _, data in held_slots(settings))


def take_over_claim(settings: Settings, keys: set[tuple[int, int]], anchor: Proc, record: JsonObj) -> bool:
    for k, data in held_slots(settings):
        if get_str(data, "mode") != "claim" or anchor_key(data, "claim") not in keys:
            continue
        request = settings.state / f"slot-{k}.takeover.json"
        deadline = time.monotonic() + max(3.0, 4 * settings.poll)
        sent = False
        try:
            while time.monotonic() < deadline:
                now = load_json(settings.state / f"slot-{k}.json") or {}
                if get_str(now, "mode") == "anchored" and anchor_key(now, "anchor") == anchor.key:
                    return True
                if not sent and get_int(now, "holder") > 0:
                    write_json(request, {**record, "target_holder": get_int(now, "holder")})
                    sent = True
                time.sleep(min(0.05, settings.poll))
        finally:
            request.unlink(missing_ok=True)
    return False


def release_slot(settings: Settings, slot: int) -> int:
    """Ask a verified holder to release a slot, waiting briefly for its flock to clear."""
    if slot < 0:
        print(f"build-queue: invalid slot {slot}", file=sys.stderr)
        return 2
    with locked(settings.state / "queue.lock"):
        held = dict(held_slots(settings))
        record = held.get(slot)
        if record is None:
            print(f"build-queue: slot {slot} is not held", file=sys.stderr)
            return 1
        holder = get_int(record, "holder")
        holder_start = get_int(record, "holder_start", -1)
        proc = read_proc(holder)
        if holder <= 0 or holder_start < 0 or proc is None or proc.start != holder_start:
            print(f"build-queue: slot {slot} has no verified holder", file=sys.stderr)
            return 1
        write_json(settings.state / f"slot-{slot}.release.json", {"holder": holder, "holder_start": holder_start})
    deadline = time.monotonic() + max(1.0, 4 * settings.poll)
    while time.monotonic() < deadline:
        if slot not in dict(held_slots(settings)):
            print(f"build-queue: released slot {slot}")
            return 0
        time.sleep(min(0.05, settings.poll))
    print(f"build-queue: holder for slot {slot} did not release it", file=sys.stderr)
    return 1
