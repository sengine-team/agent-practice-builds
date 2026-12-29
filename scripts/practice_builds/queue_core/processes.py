"""Read process identity, ancestry and memory from /proc."""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass
from pathlib import Path

from ..host import PROC
from .settings import KIB_PER_GIB


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    start: int
    argv: tuple[str, ...]

    @property
    def name(self) -> str:
        return Path(self.argv[0]).name.lstrip("-") if self.argv else ""

    @property
    def key(self) -> tuple[int, int]:
        return (self.pid, self.start)


def read_proc(pid: int) -> Proc | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    if len(fields) < 20:
        return None
    argv = tuple(part.decode(errors="replace") for part in raw.split(b"\0") if part)
    return Proc(pid, int(fields[1]), int(fields[19]), argv)


def ancestors(pid: int) -> list[Proc]:
    found: list[Proc] = []
    me = read_proc(pid)
    current = me.ppid if me else 0
    while current > 1 and len(found) < 64:
        proc = read_proc(current)
        if proc is None:
            break
        found.append(proc)
        current = proc.ppid
    return found


def alive(key: tuple[int, int]) -> bool:
    proc = read_proc(key[0])
    return proc is not None and proc.start == key[1]


def child_pids(pid: int) -> list[int] | None:
    """Children of pid from /proc/<pid>/task/*/children, or None when unreadable."""
    found: list[int] = []
    try:
        tasks = tuple(Path(f"/proc/{pid}/task").iterdir())
        for task in tasks:
            found.extend(int(c) for c in (task / "children").read_text(encoding="utf-8").split())
    except (OSError, ValueError):
        return None
    return found


def all_children() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    for entry in PROC.iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError, IndexError, ValueError):
                ppid = int((entry / "stat").read_text(encoding="utf-8").rpartition(")")[2].split()[1])
                children.setdefault(ppid, []).append(int(entry.name))
    return children


def tree_anon_gib(root: int, exclude: int) -> float:
    """Sum RssAnon over root and its descendants: the RAM a build takes from MemAvailable."""
    me = os.getpid()
    table = None if Path(f"/proc/{me}/task/{me}/children").exists() else all_children()
    total_kib, todo = 0, [root]
    while todo:
        pid = todo.pop()
        children = child_pids(pid) if table is None else table.get(pid, [])
        if children is None:
            table = all_children()
            children = table.get(pid, [])
        todo.extend(children)
        if pid == exclude:
            continue
        with contextlib.suppress(OSError, ValueError):
            for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
                if line.startswith("RssAnon:"):
                    total_kib += int(line.split()[1])
    return total_kib / KIB_PER_GIB


def descendants(pid: int, exclude: int) -> list[int]:
    """Return live descendants of pid, excluding a detached queue holder."""
    found: list[int] = []
    seen: set[int] = {pid, exclude}
    table: dict[int, list[int]] | None = None
    todo = [pid]
    while todo:
        current = todo.pop()
        children = child_pids(current) if table is None else table.get(current, [])
        if children is None:
            table = all_children()
            children = table.get(current, [])
        for child in children:
            if child in seen:
                continue
            seen.add(child)
            if read_proc(child) is None:
                continue
            found.append(child)
            todo.append(child)
    return found
