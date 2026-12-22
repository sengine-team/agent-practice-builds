from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from typing import final, override

from tests.perf_support import (
    PERF_SUPPORT_VERSION,
    AllocationSample,
    CgroupMemory,
    DaemonSample,
    ProcIo,
    WorkCounters,
    assert_retained_at_most,
    daemon_delta,
    daemon_sample,
    measure_allocations,
    read_cgroup_memory,
    read_proc_io,
    retained_allocation_delta,
)


@final
class PerfSupportTests(unittest.TestCase):
    tempdir: tempfile.TemporaryDirectory[str]
    root: Path
    counters: WorkCounters

    @override
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.counters = WorkCounters(root=self.root)

    @override
    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_file_boundaries_count_actual_bytes_and_relative_paths(self) -> None:
        target = self.root / "nested" / "data.bin"
        target.parent.mkdir()
        target.write_bytes(b"abcdef")
        before = self.counters.snapshot()
        with self.counters.open_binary(target) as reader:
            self.assertEqual(reader.read(2), b"ab")
            buffer = bytearray(3)
            self.assertEqual(reader.readinto(buffer), 3)
            self.assertEqual(reader.readline(), b"f")
        self.counters.stat(target)
        self.assertEqual(self.counters.listdir(target.parent), [target])
        WorkCounters.assert_exact(self.counters.delta(before), {"opens:nested/data.bin": 1, "bytes_read:nested/data.bin": 6, "stats:nested/data.bin": 1, "listings:nested": 1})
        self.counters.assert_seen("opens:nested/data.bin", "bytes_read:nested/data.bin")

    def test_exact_absent_seen_reset_and_invalid_units_fail(self) -> None:
        self.counters.record("parses", "one")
        snapshot = self.counters.snapshot()
        WorkCounters.assert_absent(snapshot, "parses:two", "bytes_read:any")
        with self.assertRaisesRegex(AssertionError, "unexpected work"):
            WorkCounters.assert_absent(snapshot, "parses:one")
        with self.assertRaisesRegex(AssertionError, "instrumentation"):
            self.counters.assert_seen("opens:missed")
        with self.assertRaises(ValueError):
            self.counters.record("parses", units=-1)
        self.counters.reset()
        WorkCounters.assert_exact(self.counters.snapshot(), {})
        with self.assertRaisesRegex(AssertionError, "instrumentation"):
            self.counters.assert_seen("parses:one")
        with self.assertRaisesRegex(AssertionError, "unexpected parses work"):
            WorkCounters.assert_kind_absent(snapshot, "parses")

    def test_parse_decompress_network_and_subprocess_boundaries(self) -> None:
        def greet(name: str) -> str:
            return f"hello {name}"

        self.assertEqual(self.counters.parse_json("manifest", b'{"ok": true}'), {"ok": True})
        self.assertEqual(self.counters.decompress("bundle", bytes.upper, b"zip"), b"ZIP")
        self.assertEqual(self.counters.network_call("fetch", greet, "world"), "hello world")
        result = self.counters.run_subprocess("python-version", [sys.executable, "-c", "print('ok')"])
        self.assertEqual(result.stdout.strip(), "ok")
        WorkCounters.assert_exact(self.counters.snapshot(), {"parses:manifest": 1, "decompressions:bundle": 1, "network_calls:fetch": 1, "subprocesses:python-version": 1})

    def test_sqlite_counts_named_queries_and_requires_hot_index(self) -> None:
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("CREATE INDEX item_name ON items(name)")
        connection.execute("INSERT INTO items(name) VALUES ('one')")
        rows = self.counters.sqlite_execute(connection, "lookup", "SELECT id FROM items WHERE name = ?", ("one",)).fetchall()
        plan = self.counters.sqlite_query_plan(connection, "lookup-plan", "SELECT id FROM items WHERE name = ?", ("one",))
        self.assertEqual(rows, [(1,)])
        WorkCounters.assert_indexed_plan(plan, "item_name")
        with self.assertRaisesRegex(AssertionError, "did not use"):
            WorkCounters.assert_indexed_plan(plan, "missing_index")
        WorkCounters.assert_exact(self.counters.snapshot(), {"sqlite_queries:lookup": 1, "sqlite_queries:lookup-plan": 1})

    def test_allocation_peak_and_retained_delta_are_observable(self) -> None:
        self.assertEqual(PERF_SUPPORT_VERSION, "1.0.0")
        value, sample = measure_allocations(lambda: bytes(2048))
        self.assertEqual(value, bytes(2048))
        self.assertIsInstance(sample, AllocationSample)
        self.assertGreaterEqual(sample.peak, sample.current)
        sample.assert_peak_at_most(sample.peak)
        with self.assertRaisesRegex(AssertionError, "peak"):
            sample.assert_peak_at_most(sample.peak - 1)
        retained_entries: list[bytes] = []
        retained = retained_allocation_delta(lambda: retained_entries.append(bytes(8192)))
        self.assertGreater(retained, 0)
        assert_retained_at_most(retained, retained)
        with self.assertRaisesRegex(AssertionError, "retained"):
            assert_retained_at_most(retained, 0)

    def test_allocation_measurement_requires_isolation_and_restores_tracing_on_failure(self) -> None:
        def fail() -> object:
            raise RuntimeError("expected")

        with self.assertRaisesRegex(RuntimeError, "expected"):
            measure_allocations(fail)
        self.assertFalse(tracemalloc.is_tracing())
        with self.assertRaisesRegex(RuntimeError, "expected"):
            retained_allocation_delta(fail)
        self.assertFalse(tracemalloc.is_tracing())
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with self.assertRaisesRegex(RuntimeError, "isolated process"):
            measure_allocations(lambda: None)
        with self.assertRaisesRegex(RuntimeError, "isolated process"):
            retained_allocation_delta(lambda: None)
        self.assertTrue(tracemalloc.is_tracing())

    @unittest.skipUnless(Path("/proc/self/io").exists(), "needs Linux /proc/<pid>/io")
    def test_proc_and_cgroup_diagnostics_and_delta(self) -> None:
        proc = read_proc_io(os.getpid())
        self.assertGreaterEqual(proc.rchar, 0)
        with tempfile.TemporaryDirectory() as directory:
            cgroup = Path(directory)
            (cgroup / "memory.stat").write_text("anon 17\nfile 23\n", encoding="utf-8")
            memory = read_cgroup_memory(cgroup)
            self.assertEqual(memory, CgroupMemory(file=23, anon=17))
            sample = daemon_sample(os.getpid(), cgroup)
        self.assertGreaterEqual(sample.proc_io.rchar, 0)
        self.assertEqual(sample.memory, CgroupMemory(file=23, anon=17))
        delta = daemon_delta(DaemonSample(proc_io=ProcIo(rchar=4), memory=CgroupMemory(file=9, anon=12)), DaemonSample(proc_io=ProcIo(rchar=7), memory=CgroupMemory(file=3, anon=20)))
        self.assertEqual(delta, DaemonSample(proc_io=ProcIo(rchar=3), memory=CgroupMemory(file=-6, anon=8)))
