from __future__ import annotations

import os
import sys
import time
import unittest
from unittest import mock

from scripts.practice_builds.scratch_cleanup import mount_table
from scripts.practice_builds.scratch_cleanup import mounts as clean_scratch_mounts

if __package__:
    from .clean_scratch_fixture import CleanScratchCase
else:
    from clean_scratch_fixture import CleanScratchCase


class CleanScratchMountsTests(CleanScratchCase):
    @unittest.skipUnless(sys.platform=="linux","Linux mountinfo")
    def test_mount_table_must_be_complete(self) -> None:
        line = b"1 0 0:1 / / rw - tmpfs none rw\n"
        for data in (line[:-1],line+line,line+b"2 1 0:2 / /tmp/foo\\999 rw - tmpfs none rw\n"):
            with mock.patch("pathlib.Path.read_bytes",return_value=data), self.assertRaises(OSError):
                mount_table.mount_points()

    def test_scan_flags_declared_mount_boundary(self) -> None:
        tree = self.stale_dir(self.fast, "aoci.declared")
        nested = tree / "mp"
        nested.mkdir()
        scanned = clean_scratch_mounts.scan(tree, frozenset({nested}))
        self.assertTrue(scanned.cross_device)

    def test_scan_stops_once_a_recent_entry_is_seen(self) -> None:
        tree = self.stale_dir(self.disk, "PROJECT.big")
        for name in ("a", "b", "c"):
            (tree / name).mkdir()
        with mock.patch("scripts.practice_builds.scratch_cleanup.mounts.os.scandir", wraps=os.scandir) as scandir:
            self.assertGreater(clean_scratch_mounts.scan(tree, recent_after=time.time() - 3600).newest, time.time() - 3600)
            self.assertEqual(scandir.call_count, 0)
            full = clean_scratch_mounts.scan(tree)
            self.assertEqual(clean_scratch_mounts.scan(tree, recent_after=time.time() + 3600), full)
            self.assertEqual(scandir.call_count, 8)


if __name__ == "__main__":
    unittest.main()
