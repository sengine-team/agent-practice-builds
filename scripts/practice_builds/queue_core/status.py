"""Report who holds and who waits."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, cast

from .heavy_status import format_heavy_status, heavy_status_data
from .priority import RANK_NAMES, effective_rank, queue_order
from .settings import fmt_secs, meminfo_gib
from .slots import held_slots
from .state_files import get_int, get_num, get_str
from .waiting import live_tickets

if TYPE_CHECKING:

    from .settings import Settings
    from .state_files import JsonObj


def status_data(settings: Settings) -> JsonObj:
    now = time.time()
    held: list[JsonObj] = []
    for k, data in held_slots(settings):
        held.append({"slot": k, "mode": get_str(data, "mode", "unknown"), "holder_pid": get_int(data, "holder"), "anchor_pid": get_int(data, "anchor_pid") or None, "repo": get_str(data, "repo", "?"), "class": get_str(data, "class", "?"), "priority": RANK_NAMES[min(2, max(0, get_int(data, "rank", 1)))], "held_seconds": round(now - get_num(data, "started", now), 1), "estimate_gib": get_num(data, "estimate_gib"), "rss_gib": get_num(data, "rss_gib")})
    waiting: list[JsonObj] = [
        {"position": i + 1, "seq": t.seq, "pid": t.pid, "repo": t.repo, "class": t.cls, "priority": RANK_NAMES[t.rank], "effective_priority": RANK_NAMES[effective_rank(t.rank, now - t.arrived)], "waited_seconds": round(now - t.arrived, 1), "estimate_gib": t.estimate_gib}
        for i, t in enumerate(queue_order(live_tickets(settings), now))
    ]
    mem = meminfo_gib(settings.meminfo)
    return {
        "slots": settings.slots,
        "mem_available_gib": round(mem[0], 2) if mem else None,
        "held": held,
        "waiting": waiting,
        "heavy_lane": heavy_status_data(settings.state, now),
    }


def print_status(settings: Settings, as_json: bool) -> int:
    data = status_data(settings)
    if as_json:
        print(json.dumps(data, indent=2))
        return 0
    held = cast("list[JsonObj]", data["held"])
    waiting = cast("list[JsonObj]", data["waiting"])
    mem = data["mem_available_gib"]
    print(f"build-queue: {len(held)} of {settings.slots} slots held, {len(waiting)} waiting; MemAvailable {mem if mem is not None else '?'} GiB")
    for h in held:
        owner = f"anchor {h['anchor_pid']}" if h["mode"] == "anchored" else "bare claim"
        print(f"  slot {h['slot']}: {h['repo']} {h['class']} ({h['priority']}), held {fmt_secs(get_num(h, 'held_seconds'))}, holder {h['holder_pid']}, {owner}, rss {get_num(h, 'rss_gib'):.1f} of est {get_num(h, 'estimate_gib'):.1f} GiB")
    for w in waiting:
        print(f"  waiting {w['position']}: {w['repo']} {w['class']} ({w['priority']}, now {w['effective_priority']}), pid {w['pid']}, waited {fmt_secs(get_num(w, 'waited_seconds'))}, est {get_num(w, 'estimate_gib'):.1f} GiB")
    for line in format_heavy_status(cast("JsonObj", data["heavy_lane"])):
        print(line)
    return 0
