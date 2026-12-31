from __future__ import annotations

import json
import os
import signal
import subprocess
import unittest
from typing import cast

if __package__:
    from .queue_fixture import HOLD, SCRIPTS, QueueFixture, Status
else:
    from queue_fixture import HOLD, SCRIPTS, QueueFixture, Status


class HeavyLaneTests(QueueFixture):
    def heavy_status(self) -> Status:
        return cast("Status", self.status()["heavy_lane"])

    def heavy_held(self) -> Status | None:
        return cast("Status | None", self.heavy_status()["held"])

    def heavy_waiting(self) -> list[Status]:
        return cast("list[Status]", self.heavy_status()["waiting"])

    def hold_heavy(self, release: str = "release", extra: dict[str, str] | None = None) -> subprocess.Popen[str]:
        proc = self.start("--lane", "heavy", "--", "sh", "-c", HOLD, "_", str(self.tmp / release), extra=extra)
        self.wait_until(lambda: (held := self.heavy_held()) is not None and bool(held["holder_pid"]), what="heavy lane to be held")
        return proc

    def test_serialization_non_overlapping(self) -> None:
        self.config("[build_queue]\nslots = 3\n")
        log = self.tmp / "events.log"
        cmd = 'python3 -c "import sys,time; open(sys.argv[1], \'a\').write(f\'{sys.argv[2]}:start:{time.monotonic()}\\n\'); time.sleep(0.05); open(sys.argv[1], \'a\').write(f\'{sys.argv[2]}:end:{time.monotonic()}\\n\')"'
        p1 = self.start("--lane", "heavy", "--", "sh", "-c", f"{cmd} {log} first")
        p2 = self.start("--heavy", "--", "sh", "-c", f"{cmd} {log} second")
        self.assertEqual(p1.wait(timeout=30), 0)
        self.assertEqual(p2.wait(timeout=30), 0)
        events = [line.split(":") for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0][1], "start")
        self.assertEqual(events[1][1], "end")
        self.assertEqual(events[0][0], events[1][0])
        self.assertEqual(events[2][1], "start")
        self.assertEqual(events[3][1], "end")
        self.assertLessEqual(float(events[1][2]), float(events[2][2]))

    def test_nested_reentry_does_not_deadlock(self) -> None:
        child = self.tmp / "child.sh"
        child.write_text(f'#!/bin/sh\nexec "{SCRIPTS / "wait-for-cpu"}" --lane heavy -- true\n', encoding="utf-8")
        child.chmod(0o755)
        script = f'"{SCRIPTS / "wait-for-cpu"}" --lane heavy && "{child}"'
        result = subprocess.run(["sh", "-c", script], env=self.env, cwd=self.tmp, capture_output=True, text=True, timeout=15, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_heavy_waiter_does_not_occupy_normal_slot(self) -> None:
        self.config("[build_queue]\nslots = 2\n")
        first = self.hold_heavy("release")
        second = self.start("--lane", "heavy", "--", "true")
        self.wait_until(lambda: len(self.heavy_waiting()) == 1, what="heavy waiter")
        self.assertEqual(len(self.held()), 1)
        normal = self.run_queue("--", "true")
        self.assertEqual(normal.returncode, 0, normal.stderr)
        self.assertEqual(self.release(first, "release"), 0)
        self.assertEqual(second.wait(timeout=30), 0)

    def test_stale_holder_sigkill_unblocks_waiter(self) -> None:
        self.config("[build_queue]\nslots = 2\n")
        first = self.hold_heavy("release")
        held_before = self.heavy_held()
        assert held_before is not None
        holder_pid = cast("int", held_before["holder_pid"])
        second = self.start("--lane", "heavy", "--", "sh", "-c", HOLD, "_", str(self.tmp / "release2"))
        self.wait_until(lambda: len(self.heavy_waiting()) == 1, what="second heavy job waiting")
        os.kill(holder_pid, signal.SIGKILL)
        self.wait_until(lambda: (h := self.heavy_held()) is not None and h["holder_pid"] != holder_pid, what="new heavy holder")
        self.assertEqual(self.release(second, "release2"), 0)
        self.release(first, "release")

    def test_priority_order_for_heavy_waiters(self) -> None:
        self.config("[build_queue]\nslots = 2\n")
        (self.tmp / "agent-ops.toml").write_text('[priority]\nlowrepo = "low"\nhighrepo = "high"\n', encoding="utf-8")
        first = self.hold_heavy("release")
        order_log = self.tmp / "order.log"
        low = self.start("--lane", "heavy", "--", "sh", "-c", f'echo low >> "{order_log}"', extra={"AGENT_OPS_REPO": "lowrepo"})
        self.wait_until(lambda: len(self.heavy_waiting()) == 1, what="low waiter")
        high = self.start("--lane", "heavy", "--", "sh", "-c", f'echo high >> "{order_log}"', extra={"AGENT_OPS_REPO": "highrepo"})
        self.wait_until(lambda: len(self.heavy_waiting()) == 2, what="two heavy waiters")
        self.assertEqual(self.release(first, "release"), 0)
        self.assertEqual(low.wait(timeout=30), 0)
        self.assertEqual(high.wait(timeout=30), 0)
        self.assertEqual(order_log.read_text(encoding="utf-8").splitlines(), ["high", "low"])

    def test_no_cancellation_on_timeout_or_active_release(self) -> None:
        self.config("[build_queue]\nslots = 2\n")
        first = self.hold_heavy("release")
        held_before = self.heavy_held()
        assert held_before is not None
        timed_out = self.run_queue("--lane", "heavy", "--fail-on-timeout", "--max-wait", "0.1", "--", "true")
        self.assertEqual(timed_out.returncode, 124)
        held_after = self.heavy_held()
        assert held_after is not None
        self.assertEqual(held_after["holder_pid"], held_before["holder_pid"])
        self.assertEqual(held_after["anchor_pid"], held_before["anchor_pid"])
        rel = subprocess.run([str(SCRIPTS / "build-queue"), "release", "--lane", "heavy"], env=self.env, capture_output=True, text=True, timeout=15, check=False)
        self.assertNotEqual(rel.returncode, 0)
        self.assertIn("refusing to cancel", rel.stderr)
        self.assertEqual(self.release(first, "release"), 0)

    def test_status_json_includes_heavy_lane(self) -> None:
        status = self.status()
        self.assertIn("heavy_lane", status)
        heavy = cast("Status", status["heavy_lane"])
        self.assertIsNone(heavy["held"])
        self.assertEqual(heavy["waiting"], [])
        raw = subprocess.run([str(SCRIPTS / "build-queue"), "status", "--json"], env=self.env, capture_output=True, text=True, timeout=15, check=True)
        self.assertIn("heavy_lane", json.loads(raw.stdout))


if __name__ == "__main__":
    unittest.main()
