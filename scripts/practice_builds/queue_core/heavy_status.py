"""Describe the heavy lane's holder and waiters."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from .heavy_lane import heavy_held, ordered_heavy_tickets
from .priority import RANK_NAMES, effective_rank
from .settings import fmt_secs
from .state_files import get_int, get_num, get_str

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from .state_files import JsonObj


def heavy_status_data(state: Path, now: float) -> JsonObj:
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
        for i, t in enumerate(ordered_heavy_tickets(state, now))
    ]
    return {"held": held_info, "waiting": waiting}


def format_heavy_status(heavy: Mapping[str, object]) -> Sequence[str]:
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
