from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import final, override

from tests.perf_support import (
    WorkCounters,
    assert_retained_at_most,
    measure_allocations,
    retained_allocation_delta,
)


def identity_bytes(data: bytes) -> bytes:
    return data


@final
class IncrementalJsonCollector:
    def __init__(self, root: Path, counters: WorkCounters, *, force_reread_every_tick: bool = False, force_reparse_every_tick: bool = False, unrelated_archive_every_tick: bool = False, full_buffer_every_tick: bool = False, retain_tick_entries: bool = False) -> None:
        self._root = root
        self._counters = counters
        self._fingerprints: dict[Path, tuple[int, int]] = {}
        self._contents: dict[str, object] = {}
        self._force_reread_every_tick = force_reread_every_tick
        self._force_reparse_every_tick = force_reparse_every_tick
        self._unrelated_archive_every_tick = unrelated_archive_every_tick
        self._full_buffer_every_tick = full_buffer_every_tick
        self._retain_tick_entries = retain_tick_entries
        self._full_buffer: list[bytes] = []
        self._retained_entries: list[dict[str, object]] = []

    def scan(self) -> dict[str, object]:
        paths = sorted(self._counters.listdir(self._root))
        if self._full_buffer_every_tick:
            self._full_buffer = []
            for path in paths:
                with self._counters.open_binary(path) as reader:
                    self._full_buffer.append(reader.read())
        if self._unrelated_archive_every_tick:
            self._counters.decompress("unrelated-archive", identity_bytes, b"unused")
        existing = set(paths)
        for path in set(self._fingerprints) - existing:
            self._fingerprints.pop(path)
            self._contents.pop(path.name)
        for path in paths:
            info = self._counters.stat(path)
            fingerprint = (info.st_mtime_ns, info.st_size)
            if self._fingerprints.get(path) == fingerprint:
                if self._force_reread_every_tick:
                    with self._counters.open_binary(path) as reader:
                        reader.read()
                if self._force_reparse_every_tick:
                    self._counters.parse_json(path.name, b"{}")
                continue
            with self._counters.open_binary(path) as reader:
                payload = reader.read()
            self._contents[path.name] = self._counters.parse_json(path.name, payload)
            self._fingerprints[path] = fingerprint
        if self._retain_tick_entries:
            self._retained_entries.append({name: repr(value) for name, value in self._contents.items()})
        return dict(self._contents)

    def invalidate(self, path: Path) -> None:
        self._fingerprints.pop(path)


@final
class PerfCollectorTests(unittest.TestCase):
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

    def test_incremental_scanner_has_zero_unchanged_content_work_and_one_change_work(self) -> None:
        for fixture_count in (250, 1000):
            with self.subTest(fixture_count=fixture_count):
                items = self.root / f"items-{fixture_count}"
                items.mkdir()
                for number in range(fixture_count):
                    (items / f"{number:04}.json").write_text(f'{{"value": {number}}}', encoding="utf-8")
                collector = IncrementalJsonCollector(items, self.counters)
                cold_before = self.counters.snapshot()
                cold_output = collector.scan()
                cold = self.counters.delta(cold_before)
                self.assertEqual(len(cold_output), fixture_count)
                self.assertEqual(cold_output["0123.json"], {"value": 123})
                self.assertEqual(sum(value for key, value in cold.counts.items() if key.startswith("opens:")), fixture_count)
                self.assertEqual(sum(value for key, value in cold.counts.items() if key.startswith("parses:")), fixture_count)
                self.assertEqual(sum(value for key, value in cold.counts.items() if key.startswith("bytes_read:")), sum(len(path.read_bytes()) for path in items.iterdir()))
                warm_before = self.counters.snapshot()
                self.assertEqual(collector.scan(), cold_output)
                warm = self.counters.delta(warm_before)
                WorkCounters.assert_kind_absent(warm, "opens")
                WorkCounters.assert_kind_absent(warm, "bytes_read")
                WorkCounters.assert_kind_absent(warm, "parses")
                self.assertEqual(warm.counts[f"listings:items-{fixture_count}"], 1)
                self.assertEqual(sum(value for key, value in warm.counts.items() if key.startswith("stats:")), fixture_count)
                changed = items / "0123.json"
                changed_payload = b'{"value": 123, "changed": true}'
                changed.write_bytes(changed_payload)
                one_change_before = self.counters.snapshot()
                changed_output = collector.scan()
                one_change = self.counters.delta(one_change_before)
                self.assertEqual(changed_output["0123.json"], {"value": 123, "changed": True})
                self.assertEqual({key: value for key, value in one_change.counts.items() if key.startswith("opens:")}, {f"opens:items-{fixture_count}/0123.json": 1})
                self.assertEqual({key: value for key, value in one_change.counts.items() if key.startswith("parses:")}, {"parses:0123.json": 1})
                self.assertEqual({key: value for key, value in one_change.counts.items() if key.startswith("bytes_read:")}, {f"bytes_read:items-{fixture_count}/0123.json": len(changed_payload)})
                changed.unlink()
                self.assertNotIn("0123.json", collector.scan())

    def test_incremental_scanner_new_file_and_invalidation_work_are_separate(self) -> None:
        items = self.root / "items"
        items.mkdir()
        for number in range(3):
            (items / f"{number:04}.json").write_text(f'{{"value": {number}}}', encoding="utf-8")
        collector = IncrementalJsonCollector(items, self.counters)
        collector.scan()
        collector.scan()
        added = items / "added.json"
        added.write_text('{"value": 4}', encoding="utf-8")
        new_before = self.counters.snapshot()
        self.assertEqual(collector.scan()["added.json"], {"value": 4})
        new_delta = self.counters.delta(new_before)
        self.assertEqual({key: value for key, value in new_delta.counts.items() if key.startswith("opens:")}, {"opens:items/added.json": 1})
        self.assertEqual({key: value for key, value in new_delta.counts.items() if key.startswith("parses:")}, {"parses:added.json": 1})
        invalidated = items / "0001.json"
        collector.invalidate(invalidated)
        invalidation_before = self.counters.snapshot()
        collector.scan()
        invalidation_delta = self.counters.delta(invalidation_before)
        self.assertEqual({key: value for key, value in invalidation_delta.counts.items() if key.startswith("opens:")}, {"opens:items/0001.json": 1})
        self.assertEqual({key: value for key, value in invalidation_delta.counts.items() if key.startswith("parses:")}, {"parses:0001.json": 1})

    def test_incremental_scanner_work_mutants_fail_invariants(self) -> None:
        items = self.root / "items"
        items.mkdir()
        (items / "item.json").write_text('{"value": 1}', encoding="utf-8")
        mutations = ((IncrementalJsonCollector(items, self.counters, force_reread_every_tick=True), "opens"), (IncrementalJsonCollector(items, self.counters, force_reparse_every_tick=True), "parses"), (IncrementalJsonCollector(items, self.counters, unrelated_archive_every_tick=True), "decompressions"))
        for collector, kind in mutations:
            collector.scan()
            before = self.counters.snapshot()
            collector.scan()
            with self.assertRaisesRegex(AssertionError, f"unexpected {kind} work"):
                WorkCounters.assert_kind_absent(self.counters.delta(before), kind)

    def test_incremental_scanner_memory_bounds_reject_full_buffer_and_retained_entry_mutants(self) -> None:
        padding = "x" * 8192
        peak_bounds = {250: 500_000, 1000: 2_000_000}
        retained_bound = 100_000

        def run_ticks(scanner: IncrementalJsonCollector) -> list[dict[str, object]]:
            return [scanner.scan() for _ in range(8)]

        for fixture_count, peak_bound in peak_bounds.items():
            with self.subTest(fixture_count=fixture_count):
                items = self.root / f"memory-items-{fixture_count}"
                items.mkdir()
                for number in range(fixture_count):
                    (items / f"{number:04}.json").write_text(f'{{"value": {number}, "padding": "{padding}"}}', encoding="utf-8")
                collector = IncrementalJsonCollector(items, self.counters)
                self.assertEqual(len(collector.scan()), fixture_count)
                _, warm_sample = measure_allocations(collector.scan)
                warm_sample.assert_peak_at_most(peak_bound)
                assert_retained_at_most(retained_allocation_delta(lambda scanner=collector: run_ticks(scanner)), retained_bound)
                full_buffer_mutant = IncrementalJsonCollector(items, self.counters, full_buffer_every_tick=True)
                full_buffer_mutant.scan()
                _, full_buffer_sample = measure_allocations(full_buffer_mutant.scan)
                with self.assertRaisesRegex(AssertionError, "peak"):
                    full_buffer_sample.assert_peak_at_most(peak_bound)
                retained_entry_mutant = IncrementalJsonCollector(items, self.counters, retain_tick_entries=True)
                retained_entry_mutant.scan()
                retained_delta = retained_allocation_delta(lambda scanner=retained_entry_mutant: run_ticks(scanner))
                with self.assertRaisesRegex(AssertionError, "retained"):
                    assert_retained_at_most(retained_delta, retained_bound)
