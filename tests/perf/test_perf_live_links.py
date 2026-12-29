"""Bound work when many runtime files resolve to the same checkout."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.practice_builds.live_links.targets import work_tree
from tests.perf.support import WorkCounters, measure_allocations


class LiveLinkBudgets(unittest.TestCase):
    def test_git_probes_follow_distinct_paths(self) -> None:
        for size in (32, 512):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as folder:
                # The cache retains every original path, the new path, bin and the checkout.
                self.assertEqual(self.check_scan(Path(folder), size), size + 3)

    def check_scan(self, root: Path, size: int) -> int:
        (root / ".git").mkdir()
        targets = [root / "bin" / str(i) for i in range(size)]
        cache: dict[Path, Path | None] = {}
        counters = WorkCounters()
        exists = Path.exists

        def probe(path: Path) -> bool:
            counters.record("probe")
            return exists(path)

        def scan() -> bool:
            return all(work_tree(target, cache) == root for target in targets)

        with patch.object(Path, "exists", probe):
            for probes in (size + 2, 0, 1):
                if probes == 1:
                    targets[-1] = root / "bin" / "new"
                before = counters.snapshot()
                ok, sample = measure_allocations(scan)
                self.assertTrue(ok)
                counters.assert_exact(counters.delta(before), {"probe": probes} if probes else {})
                counters.assert_seen("probe")
                sample.assert_peak_at_most(1024 * 1024 if probes > 1 else 64 * 1024)
        return len(cache)
