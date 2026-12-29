"""Rank jobs by repository, division and waiting time."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .state_files import as_obj, get_str

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

RANK_NAMES = ("high", "normal", "low")
AGING_SECONDS = 1800.0


@dataclass(frozen=True)
class TicketInfo:
    seq: int
    pid: int
    rank: int
    arrived: float
    repo: str
    cls: str
    estimate_gib: float


def repo_name() -> str:
    env = os.environ.get("AGENT_OPS_REPO")
    if env:
        return Path(env).name
    try:
        out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is not None and out.returncode == 0 and out.stdout.strip():
        common = Path(out.stdout.strip())
        return (common.parent if common.name == ".git" else common).name.removesuffix(".git")
    return Path.cwd().name


def to_rank(value: object) -> int | None:
    if isinstance(value, str) and value.lower() in RANK_NAMES:
        return RANK_NAMES.index(value.lower())
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2:
        return value
    return None


def priority_rank(config: Mapping[str, object], repo: str, division: str | None) -> int:
    table = as_obj(config.get("priority")) or {}
    divisions = as_obj(config.get("divisions")) or {}
    names: list[str] = [repo]
    seen: set[str] = set()
    while division and division not in seen:
        seen.add(division)
        names.append(division)
        division = get_str(as_obj(divisions.get(division)) or {}, "parent") or None
    for name in names:
        rank = to_rank(table.get(name))
        if rank is not None:
            return rank
    return 1


def effective_rank(rank: int, waited: float) -> int:
    return max(0, rank - int(max(0.0, waited) // AGING_SECONDS))


def queue_order(tickets: Sequence[TicketInfo], now: float) -> list[TicketInfo]:
    return sorted(tickets, key=lambda t: (effective_rank(t.rank, now - t.arrived), t.seq))
