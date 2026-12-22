from __future__ import annotations

import sys
import unittest
from unittest import mock

from scripts import clean_scratch_mounts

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
                clean_scratch_mounts.mount_points()

    def test_scan_flags_declared_mount_boundary(self) -> None:
        tree = self.stale_dir(self.fast, "aoci.declared")
        nested = tree / "mp"
        nested.mkdir()
        scanned = clean_scratch_mounts.scan(tree, frozenset({nested}))
        self.assertTrue(scanned.cross_device)



if __name__ == "__main__":
    unittest.main()
