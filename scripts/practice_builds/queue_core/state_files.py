"""JSON records, flocks and tickets in the queue's state folder."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path

JsonObj = dict[str, object]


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


@dataclass(frozen=True)
class LineFiles:
    """Where one line keeps its tickets, its lock and its last number, inside the state folder."""

    tickets: str
    lock: str
    last: str


SLOT_LINE = LineFiles("waiters", "queue.lock", "seq")


class Ticket:
    """A waiter's place in line: <tickets>/<seq>.json, flocked by its owner while waiting."""

    def __init__(self, state: Path, info: JsonObj, files: LineFiles = SLOT_LINE) -> None:
        self.waiters: Path = state / files.tickets
        self.waiters.mkdir(parents=True, exist_ok=True)
        self.info: JsonObj = info
        self.fd: int = -1
        with locked(state / files.lock):
            seq_path = state / files.last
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
