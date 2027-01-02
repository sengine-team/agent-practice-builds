"""Deterministic work and allocation budgets for production procfs and test-audit scanners."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import final, override
from unittest.mock import patch

from scripts.practice_builds.scratch_cleanup import procfs
from scripts.smell_audit.files import discover_test_files
from scripts.smell_audit.python_checks import audit_python
from scripts.smell_audit.source_text import AuditConfig
from tests.perf import audit_work
from tests.perf.support import (
    WorkCounters,
    assert_retained_at_most,
    measure_allocations,
    retained_allocation_delta,
)


def _populate_synthetic_proc(proc_root: Path, scratch_root: Path, pid_count: int) -> Path:
    shared_maps = "\n".join(f"7f000000{i:04x}-7f000001{i:04x} r-xp 00000000 fd:01 {i} /usr/lib/libshared_{i}.so" for i in range(40))
    active_run = scratch_root / "active-run"
    active_run.mkdir(parents=True, exist_ok=True)
    active_file = active_run / "data.bin"
    active_file.write_bytes(b"ok")
    for idx in range(pid_count):
        pid_dir = proc_root / str(10_000 + idx)
        (pid_dir / "fd").mkdir(parents=True)
        (pid_dir / "cwd").symlink_to(Path("/usr"))
        (pid_dir / "root").symlink_to(Path("/"))
        (pid_dir / "fd" / "0").symlink_to(Path("/dev/null"))
        maps_text = shared_maps
        if idx == 0:
            maps_text += f"\n7f1000000000-7f1000001000 r--p 00000000 fd:01 999 {active_file}\n"
        (pid_dir / "maps").write_text(maps_text + "\n", encoding="utf-8")
        (pid_dir / "environ").write_bytes(b"PATH=/usr/bin\0HOME=/tmp\0")
        (pid_dir / "cmdline").write_bytes(b"/usr/bin/python3\0/usr/lib/app.py\0")
    return active_run


@final
class ProductionScannerBudgets(unittest.TestCase):
    tempdir: tempfile.TemporaryDirectory[str]
    root: Path

    @override
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.root = Path(self.tempdir.name)

    @override
    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def assert_procfs_scale(self, pid_count: int, peak_bound: int) -> None:
        proc_root = self.root / f"proc-{pid_count}"
        scratch_root = self.root / f"scratch-{pid_count}"
        active_run = _populate_synthetic_proc(proc_root, scratch_root, pid_count)
        counters = WorkCounters()
        real_realpath = os.path.realpath

        def counted_realpath(target: str) -> str:
            counters.record("realpath")
            return real_realpath(target)

        with patch.object(procfs, "PROC", proc_root), patch.object(os.path, "realpath", counted_realpath):
            before = counters.snapshot()
            found, sample = measure_allocations(lambda: procfs.process_paths_in_use(roots=(scratch_root,)))
            delta = counters.delta(before)
            retained = retained_allocation_delta(lambda: [procfs.process_paths_in_use(roots=(scratch_root,)) for _ in range(3)])
        self.assertIn(active_run, found)
        self.assertNotIn(Path("/usr/lib/libshared_0.so"), found)
        counters.assert_seen("realpath")
        self.assertEqual(delta.counts.get("realpath"), 3)
        sample.assert_peak_at_most(peak_bound)
        assert_retained_at_most(retained, 64 * 1024)

    @unittest.skipUnless(sys.platform == "linux", "procfs snapshot runs on Linux")
    def test_procfs_dedupes_and_filters_before_realpath_and_path_expansion(self) -> None:
        for pid_count, peak_bound in ((16, 256 * 1024), (64, 512 * 1024)):
            with self.subTest(pid_count=pid_count):
                self.assert_procfs_scale(pid_count, peak_bound)

    def assert_smell_audit_scale(self, file_count: int, peak_bound: int) -> None:
        repo = self.root / f"repo-{file_count}"
        (repo / "tests").mkdir(parents=True)
        for skipped in ("node_modules", ".venv", "__pycache__"):
            decoy = repo / skipped / "deep"
            decoy.mkdir(parents=True)
            (decoy / "test_ignored.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        body = "def test_ok():\n    assert 1 + 1 == 2\n"
        for idx in range(file_count):
            (repo / "tests" / f"test_mod_{idx:02d}.py").write_text(body, encoding="utf-8")
        counters = WorkCounters(root=repo)
        real_iterdir = Path.iterdir

        def counted_iterdir(path: Path) -> list[Path]:
            counters.record("listings", str(path))
            return list(real_iterdir(path))

        def scan_all() -> int:
            targets = discover_test_files([str(repo)], {"python"})
            return sum(len(audit_python(path.name, path.read_text(encoding="utf-8"), AuditConfig())) for path, _ in targets)

        with patch.object(Path, "iterdir", counted_iterdir):
            before = counters.snapshot()
            findings, sample = measure_allocations(scan_all)
            delta = counters.delta(before)
        self.assertEqual(findings, 0)
        counters.assert_seen(f"listings:{repo / 'tests'}")
        self.assertEqual(sum(delta.counts.values()), 2)
        for key in delta.counts:
            self.assertNotIn("node_modules", key)
            self.assertNotIn(".venv", key)
        sample.assert_peak_at_most(peak_bound)

    def test_smell_audit_prunes_skipped_dirs_and_bounds_allocations(self) -> None:
        for file_count, peak_bound in ((8, 256 * 1024), (32, 512 * 1024)):
            with self.subTest(file_count=file_count):
                self.assert_smell_audit_scale(file_count, peak_bound)

    def test_audit_tests_work_budget_counts_single_pass_reads_and_pruning(self) -> None:
        counts = audit_work.measure()
        self.assertEqual(counts["dirs.listed"], 2)
        self.assertEqual(counts["files.read"], audit_work.TOTAL_TEST_FILES)
        self.assertEqual(counts["ast.parses"], audit_work.PY_FILES * 3)
        self.assertGreater(counts["bytes.read"], 0)


if __name__ == "__main__":
    unittest.main()
