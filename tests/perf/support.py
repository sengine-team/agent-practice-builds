"""Dependency-free counters and diagnostics for deterministic performance tests.

Copy this module into a consumer's test package and inject its wrappers where
the consumer performs work.  A zero count is meaningful only after
``assert_seen`` proves the wrapper was installed on the exercised path.
"""

from __future__ import annotations

import gc
import json
import subprocess
import tracemalloc
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ParamSpec, TypeVar, final

if TYPE_CHECKING:
    import os
    import sqlite3
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from io import BufferedReader
    from types import TracebackType


P = ParamSpec("P")
T = TypeVar("T")
PERF_SUPPORT_VERSION = "1.0.0"


@dataclass(frozen=True)
class WorkSnapshot:
    """An immutable point-in-time copy of named work totals."""

    counts: Mapping[str, int]


@dataclass(frozen=True)
class AllocationSample:
    """Python-traced allocation totals in bytes, after fixture collection."""

    current: int
    peak: int

    def assert_peak_at_most(self, maximum: int) -> None:
        """Fail when a streaming allocation peak exceeds its calibrated bound."""
        if self.peak > maximum:
            raise AssertionError(f"allocation peak {self.peak} exceeds bound {maximum}")


@dataclass(frozen=True)
class ProcIo:
    """The process ``rchar`` value from Linux ``/proc/<pid>/io``."""

    rchar: int


@dataclass(frozen=True)
class CgroupMemory:
    """Linux cgroup memory split between file cache and anonymous memory."""

    file: int
    anon: int


@dataclass(frozen=True)
class DaemonSample:
    """A diagnostic sample of daemon reads and cgroup memory."""

    proc_io: ProcIo
    memory: CgroupMemory


@final
class WorkCounters:
    """Record real work at injected boundaries and assert exact deltas."""

    def __init__(self, *, root: Path | None = None) -> None:
        self._counts: Counter[str] = Counter()
        self._seen: set[str] = set()
        self._root: Path | None = root.resolve() if root is not None else None

    def record(self, kind: str, operation: str = "", units: int = 1) -> None:
        """Add units for a kind and optional path or operation name."""
        if units < 0:
            raise ValueError("work units must be non-negative")
        key = self._key(kind, operation)
        self._seen.add(key)
        self._counts[key] += units

    def snapshot(self) -> WorkSnapshot:
        """Return a stable snapshot suitable for later delta assertions."""
        return WorkSnapshot(dict(self._counts))

    def delta(self, before: WorkSnapshot) -> WorkSnapshot:
        """Return work added since ``before``, retaining zero-free keys only."""
        return WorkSnapshot(
            {
                key: count - before.counts.get(key, 0)
                for key, count in self._counts.items()
                if count != before.counts.get(key, 0)
            }
        )

    def reset(self) -> None:
        """Clear work totals and wrapper-installation evidence."""
        self._counts.clear()
        self._seen.clear()

    def assert_seen(self, *keys: str) -> None:
        """Prove each named wrapper was exercised before accepting a zero."""
        unseen = sorted(set(keys) - self._seen)
        if unseen:
            raise AssertionError(f"instrumentation was not exercised: {', '.join(unseen)}")

    @staticmethod
    def assert_exact(snapshot: WorkSnapshot, expected: Mapping[str, int]) -> None:
        """Require exactly these counters, including no unrelated work."""
        actual = dict(snapshot.counts)
        wanted = dict(expected)
        if actual != wanted:
            raise AssertionError(f"work mismatch: expected {wanted!r}, got {actual!r}")

    @staticmethod
    def assert_absent(snapshot: WorkSnapshot, *keys: str) -> None:
        """Require that keys have no counted work."""
        present = {key: snapshot.counts[key] for key in keys if snapshot.counts.get(key, 0)}
        if present:
            raise AssertionError(f"unexpected work: {present!r}")

    @staticmethod
    def assert_kind_absent(snapshot: WorkSnapshot, kind: str) -> None:
        """Require that an entire class of work has no nonzero counters."""
        prefix = f"{kind}:"
        present = {key: value for key, value in snapshot.counts.items() if key == kind or key.startswith(prefix)}
        if present:
            raise AssertionError(f"unexpected {kind} work: {present!r}")

    def open_binary(self, path: Path) -> CountingBinaryReader:
        """Open a binary file and count opens plus actual bytes returned."""
        name = self._name(path)
        self.record("opens", name)
        return CountingBinaryReader(path.open("rb"), self, name)

    def stat(self, path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Stat a path through a countable boundary."""
        self.record("stats", self._name(path))
        return path.stat(follow_symlinks=follow_symlinks)

    def listdir(self, path: Path) -> list[Path]:
        """List a directory through a countable boundary."""
        self.record("listings", self._name(path))
        return list(path.iterdir())

    def decompress(self, operation: str, decoder: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        """Count one archive decompression before running its decoder."""
        self.record("decompressions", operation)
        return decoder(*args, **kwargs)

    def parse_json(self, operation: str, payload: str | bytes | bytearray) -> object:
        """Count one JSON parse and return its decoded JSON value."""
        self.record("parses", operation)
        decoded: object = json.loads(payload)
        return decoded

    def sqlite_execute(
        self,
        connection: sqlite3.Connection,
        operation: str,
        query: str,
        parameters: Sequence[object] = (),
    ) -> sqlite3.Cursor:
        """Execute one SQLite statement and count it by named operation."""
        self.record("sqlite_queries", operation)
        return connection.execute(query, parameters)

    def sqlite_query_plan(
        self,
        connection: sqlite3.Connection,
        operation: str,
        query: str,
        parameters: Sequence[object] = (),
    ) -> tuple[str, ...]:
        """Return a query-specific plan while counting the plan query."""
        cursor = self.sqlite_execute(connection, operation, f"EXPLAIN QUERY PLAN {query}", parameters)
        return tuple(str(row[3]) for row in cursor)

    @staticmethod
    def assert_indexed_plan(plan: Iterable[str], index_name: str) -> None:
        """Require that a hot-query plan names its expected index."""
        details = tuple(plan)
        if not any(index_name in detail and "USING" in detail for detail in details):
            raise AssertionError(f"query plan did not use {index_name!r}: {details!r}")

    def run_subprocess(self, operation: str, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Run a text subprocess and count a launch at the call boundary."""
        self.record("subprocesses", operation)
        return subprocess.run(args, capture_output=True, text=True, check=False)

    def network_call(self, operation: str, call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        """Count a network boundary supplied by the consumer."""
        self.record("network_calls", operation)
        return call(*args, **kwargs)

    def _name(self, path: Path) -> str:
        resolved = path.resolve()
        if self._root is None:
            return resolved.as_posix()
        try:
            return resolved.relative_to(self._root).as_posix()
        except ValueError:
            return resolved.as_posix()

    @staticmethod
    def _key(kind: str, operation: str) -> str:
        if not kind:
            raise ValueError("work kind must not be empty")
        return kind if not operation else f"{kind}:{operation}"


@final
class CountingBinaryReader:
    """The small binary reader surface needed for exact actual-byte counts."""

    def __init__(self, handle: BufferedReader, counters: WorkCounters, name: str) -> None:
        self._handle: BufferedReader = handle
        self._counters: WorkCounters = counters
        self._name: str = name

    def __enter__(self) -> CountingBinaryReader:
        self._handle.__enter__()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._handle.__exit__(exc_type, exc_value, traceback)

    def read(self, size: int = -1) -> bytes:
        value = self._handle.read(size)
        self._counters.record("bytes_read", self._name, len(value))
        return value

    def readline(self, size: int = -1) -> bytes:
        value = self._handle.readline(size)
        self._counters.record("bytes_read", self._name, len(value))
        return value

    def readinto(self, buffer: bytearray) -> int:
        count = self._handle.readinto(buffer)
        self._counters.record("bytes_read", self._name, count)
        return count


def measure_allocations[T](action: Callable[[], T]) -> tuple[T, AllocationSample]:
    """Measure a fixture-free Python allocation peak around one action.

    Existing tracing would mix unrelated allocations into the sample, so this
    measurement requires an isolated process with tracing disabled.
    """
    gc.collect()
    if tracemalloc.is_tracing():
        raise RuntimeError("allocation measurement requires an isolated process with tracing disabled")
    tracemalloc.start()
    tracemalloc.reset_peak()
    try:
        result = action()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, AllocationSample(current=current, peak=peak)


def retained_allocation_delta(action: Callable[[], object]) -> int:
    """Return retained Python-traced bytes after an action and collection.

    Existing tracing would mix unrelated allocations into the sample, so this
    measurement requires an isolated process with tracing disabled.
    """
    gc.collect()
    if tracemalloc.is_tracing():
        raise RuntimeError("retained allocation measurement requires an isolated process with tracing disabled")
    tracemalloc.start()
    try:
        before, _ = tracemalloc.get_traced_memory()
        action()
        gc.collect()
        after, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return after - before


def assert_retained_at_most(delta: int, maximum: int) -> None:
    """Fail when repeated ticks retain more traced memory than their bound."""
    if delta > maximum:
        raise AssertionError(f"retained allocation delta {delta} exceeds bound {maximum}")


def read_proc_io(pid: int) -> ProcIo:
    """Read Linux process rchar; it includes cached and unrelated reads."""
    fields = _parse_numeric_fields(Path(f"/proc/{pid}/io"))
    return ProcIo(rchar=fields["rchar"])


def read_cgroup_memory(path: Path) -> CgroupMemory:
    """Read cgroup-v2 file and anonymous memory counters."""
    fields = _parse_numeric_fields(path / "memory.stat")
    return CgroupMemory(file=fields["file"], anon=fields["anon"])


def daemon_sample(pid: int, cgroup_path: Path) -> DaemonSample:
    """Read a daemon's process-I/O and cgroup-memory diagnostics together."""
    return DaemonSample(proc_io=read_proc_io(pid), memory=read_cgroup_memory(cgroup_path))


def daemon_delta(before: DaemonSample, after: DaemonSample) -> DaemonSample:
    """Return diagnostic deltas; memory may legitimately decrease."""
    return DaemonSample(
        proc_io=ProcIo(rchar=after.proc_io.rchar - before.proc_io.rchar),
        memory=CgroupMemory(
            file=after.memory.file - before.memory.file,
            anon=after.memory.anon - before.memory.anon,
        ),
    )


def _parse_numeric_fields(path: Path) -> dict[str, int]:
    fields: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, value = line.split(maxsplit=1)
        fields[key.rstrip(":")] = int(value)
    return fields
