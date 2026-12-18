from __future__ import annotations

import os
import unittest
from unittest import mock

from scripts import clean_scratch


class WindowsPidProbeTests(unittest.TestCase):
    def test_out_of_range_pid_is_not_alive_on_windows(self) -> None:
        with (
            mock.patch.object(clean_scratch.os, "name", "nt"),
            mock.patch.object(clean_scratch, "_windows_pid_alive", side_effect=AssertionError) as probe,
        ):
            self.assertFalse(clean_scratch.pid_alive(99999999999))
            self.assertFalse(clean_scratch.pid_alive(clean_scratch.MAX_WINDOWS_PID + 1))
        probe.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows process probe")
    def test_windows_probe_accepts_full_dword_range(self) -> None:
        self.assertFalse(clean_scratch.pid_alive(2**31 + 7))
        self.assertFalse(clean_scratch.pid_alive(clean_scratch.MAX_WINDOWS_PID))


if __name__ == "__main__":
    unittest.main()
