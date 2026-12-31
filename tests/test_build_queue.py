from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from typing import TYPE_CHECKING, cast
from unittest import mock

from scripts.practice_builds.queue_core import (
    anchors,
    priority,
    processes,
)
from scripts.practice_builds.queue_core.holder import Holder
from scripts.practice_builds.queue_core.settings import Settings

if TYPE_CHECKING:
    from scripts.practice_builds.queue_core.state_files import JsonObj

if __package__:
    from .queue_fixture import SCRIPTS, QueueFixture, meminfo
else:
    from queue_fixture import SCRIPTS, QueueFixture, meminfo


def ticket(seq: int, rank: int, arrived: float) -> priority.TicketInfo:
    return priority.TicketInfo(seq, 0, rank, arrived, "r", "ci", 1.0)


class OrderingUnitTests(QueueFixture):
    def test_priority_then_arrival_with_aging(self) -> None:
        now = 10_000.0
        fresh = [ticket(1, 2, now), ticket(2, 1, now), ticket(3, 0, now), ticket(4, 1, now)]
        self.assertEqual([t.seq for t in priority.queue_order(fresh, now)], [3, 2, 4, 1])
        aged = [ticket(1, 2, now - 1800), ticket(2, 1, now)]
        self.assertEqual([t.seq for t in priority.queue_order(aged, now)], [1, 2])
        self.assertEqual([priority.effective_rank(2, w) for w in (0, 1799, 1800, 3600, 99_999)], [2, 2, 1, 0, 0])

    def test_priority_lookup_repo_then_division_chain(self) -> None:
        config: dict[str, object] = {"priority": {"books": "low", "fast-repo": "high", "mid": 0}, "divisions": {"std": {"parent": "pub"}, "pub": {"parent": "books"}, "loop": {"parent": "loop"}}}
        self.assertEqual(priority.priority_rank(config, "fast-repo", "std"), 0)
        self.assertEqual(priority.priority_rank(config, "other", "std"), 2)
        self.assertEqual(priority.priority_rank(config, "mid", None), 0)
        self.assertEqual(priority.priority_rank(config, "other", "loop"), 1)
        self.assertEqual(priority.priority_rank({}, "other", None), 1)

    def test_anchor_plans_for_recipe_shell_and_bare_calls(self) -> None:
        me = processes.Proc(10, 9, 1, ("python3", "build_queue.py"))
        agent = processes.Proc(2, 1, 1, ("claude",))
        just = processes.Proc(4, 2, 1, ("just", "--justfile", "x/justfile", "ci"))
        recipe = processes.Proc(9, 4, 1, ("sh", "-eu", "-c", "if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi"))
        plan = anchors.plan_anchor(me, [recipe, just, agent], ())
        self.assertEqual((plan.mode, plan.anchor, plan.cls), ("anchored", just, "ci"))
        shell = processes.Proc(9, 2, 1, ("bash", "-c", "wait-for-cpu && uv run pytest -q"))
        plan = anchors.plan_anchor(me, [shell, agent], ())
        self.assertEqual((plan.mode, plan.anchor, plan.cls), ("anchored", shell, "pytest"))
        lone = processes.Proc(9, 2, 1, ("bash", "-lc", "wait-for-cpu --threshold 50"))
        self.assertEqual((anchors.plan_anchor(me, [lone, agent], ()).mode, anchors.plan_anchor(me, [lone, agent], ()).claim_owner), ("bare", agent))
        interactive = processes.Proc(9, 3, 1, ("-bash",))
        self.assertEqual(anchors.plan_anchor(me, [interactive, just], ()).claim_owner, interactive)
        self.assertEqual(anchors.plan_anchor(me, [agent], ("just", "test")).cls, "test")
        strict = processes.Proc(9, 2, 1, ("bash", "-euo", "pipefail", "-c", "wait-for-cpu && cd app && FOO=1 env just ci"))
        self.assertEqual((anchors.plan_anchor(me, [strict, agent], ()).anchor, anchors.plan_anchor(me, [strict, agent], ()).cls), (strict, "ci"))
        script = processes.Proc(9, 2, 1, ("bash", "-e", "tools/build.sh"))
        self.assertEqual((anchors.plan_anchor(me, [script, agent], ()).anchor, anchors.plan_anchor(me, [script, agent], ()).cls), (script, "build.sh"))


class QueueBehaviourTests(QueueFixture):
    def test_descendants_falls_back_to_parent_pid_table_when_children_unreadable(self) -> None:
        anchor = subprocess.Popen(["sleep", "5"])
        child = subprocess.Popen(["sleep", "5"])
        try:
            with mock.patch.object(processes, "child_pids", return_value=None), mock.patch.object(processes, "all_children", return_value={anchor.pid: [child.pid]}):
                self.assertEqual(processes.descendants(anchor.pid, -1), [child.pid])
        finally:
            anchor.kill()
            anchor.wait(timeout=10)
            child.kill()
            child.wait(timeout=10)

    def test_idle_anchor_reaping_leaves_a_persistent_anchor_running(self) -> None:
        anchor = subprocess.Popen(["sleep", "5"])
        try:
            proc = processes.read_proc(anchor.pid)
            self.assertIsNotNone(proc)
            assert proc is not None
            self.state.mkdir()
            settings = Settings(
                state=self.state,
                slots=1,
                default_peak_gib=11.0,
                margin_gib=4.0,
                cpu_gate_pct=0.0,
                poll=0.02,
                claim_seconds=30.0,
                idle_anchor_seconds=0.1,
                meminfo=self.tmp / "meminfo",
                loadavg=self.tmp / "loadavg",
                priority_config=self.tmp / "agent-ops.toml",
            )
            record: JsonObj = {"mode": "anchored", "anchor_pid": proc.pid, "anchor_start": proc.start, "rss_gib": 0.0, "key": "testrepo|build"}
            holder = Holder(settings, 0, record)
            holder.run()
            self.assertIsNone(anchor.poll())
        finally:
            anchor.kill()
            anchor.wait(timeout=10)

    def test_explicit_release_stops_a_verified_holder(self) -> None:
        holder = self.hold()
        released = subprocess.run([str(SCRIPTS / "build-queue"), "release", "0"], env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual((released.returncode, released.stdout), (0, "build-queue: released slot 0\n"), released.stderr)
        self.wait_until(lambda: self.held() == [], what="the explicitly released slot to free")
        holder.kill()
        holder.wait(timeout=10)

    def test_three_waiters_start_by_priority_then_arrival(self) -> None:
        (self.tmp / "agent-ops.toml").write_text('[priority]\nslowrepo = "low"\nurgent = "high"\n', encoding="utf-8")
        holder = self.hold()
        order = self.tmp / "order"
        waiters: list[subprocess.Popen[str]] = []
        for name in ("slowrepo", "plain1", "urgent", "plain2"):
            waiters.append(self.start("--", "sh", "-c", 'echo "$1" >> "$2"', "_", name, str(order), extra={"AGENT_OPS_REPO": name}))
            self.wait_for_waiters(len(waiters))
        self.assertEqual([w["repo"] for w in self.waiting()], ["urgent", "plain1", "plain2", "slowrepo"])
        self.assertEqual(self.release(holder), 0)
        self.assertEqual([w.wait(timeout=20) for w in waiters], [0, 0, 0, 0])
        self.assertEqual(order.read_text(encoding="utf-8").split(), ["urgent", "plain1", "plain2", "slowrepo"])

    def test_killed_holder_or_anchor_frees_the_slot(self) -> None:
        main = self.hold()
        holder_pid = cast("int", self.held()[0]["holder_pid"])
        os.kill(holder_pid, signal.SIGKILL)
        self.assertEqual(self.run_queue("--max-wait", "5", "--fail-on-timeout", "--", "true").returncode, 0)
        self.assertEqual(self.release(main), 0)
        second = self.hold("release2")
        second.kill()
        second.wait(timeout=10)
        self.wait_until(lambda: self.held() == [], what="the dead anchor's slot to free")
        self.assertEqual(self.run_queue("--max-wait", "5", "--fail-on-timeout", "--", "true").returncode, 0)

    def test_killed_waiter_leaves_the_line(self) -> None:
        holder = self.hold()
        waiter = self.start("--", "touch", str(self.tmp / "ran"))
        self.wait_for_waiters(1)
        waiter.send_signal(signal.SIGKILL)
        waiter.wait(timeout=10)
        self.wait_for_waiters(0)
        self.assertEqual(list((self.state / "waiters").glob("*.json")), [])
        self.assertEqual(self.release(holder), 0)
        self.assertEqual(self.run_queue("--max-wait", "5", "--fail-on-timeout", "--", "true").returncode, 0)
        self.assertFalse((self.tmp / "ran").exists())

    def test_corrupt_state_files_do_not_block(self) -> None:
        (self.state / "waiters").mkdir(parents=True)
        (self.state / "seq").write_text("garbage", encoding="utf-8")
        (self.state / "estimates.json").write_text("{not json", encoding="utf-8")
        (self.state / "slot-0.json").write_text("[1, 2", encoding="utf-8")
        (self.state / "waiters" / "7.json").write_text("\x00\x01", encoding="utf-8")
        (self.state / "slot-0.lock").write_text("junk", encoding="utf-8")
        proc = self.run_queue("--max-wait", "5", "--fail-on-timeout", "--", "build-queue", "status", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        inside = cast("dict[str, list[dict[str, object]]]", json.loads(proc.stdout))
        self.assertEqual((len(inside["held"]), inside["waiting"]), (1, []))
        self.assertFalse((self.state / "waiters" / "7.json").exists())
        self.assertTrue((self.state / "seq").read_text(encoding="utf-8").isdigit())
        grow = "import time; data = bytearray(300 * 1024 * 1024); time.sleep(0.2); print(len(data))"
        self.assertEqual(self.run_queue("--", "python3", "-c", grow).returncode, 0)
        self.wait_until(lambda: "testrepo|python3" in (self.state / "estimates.json").read_text(encoding="utf-8"), what="the python3 peak to be recorded")
        peaks = cast("dict[str, list[float]]", json.loads((self.state / "estimates.json").read_text(encoding="utf-8")))
        self.assertGreater(peaks["testrepo|python3"][-1], 0.25)

    def test_reentry_and_stale_slot_record(self) -> None:
        nested = self.run_queue("--", "sh", "-c", "wait-for-cpu --max-wait 2 --fail-on-timeout -- echo inner-ok")
        self.assertEqual((nested.returncode, nested.stdout), (0, "inner-ok\n"))
        me = processes.read_proc(os.getpid())
        assert me is not None
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "slot-0.json").write_text(json.dumps({"mode": "anchored", "anchor_pid": me.pid, "anchor_start": me.start}), encoding="utf-8")
        proc = self.run_queue("--max-wait", "5", "--fail-on-timeout", "--", "build-queue", "status", "--json")
        held = cast("dict[str, list[dict[str, object]]]", json.loads(proc.stdout))["held"]
        self.assertNotEqual(held[0]["anchor_pid"], me.pid)

    def test_just_recipe_and_shell_chain_hold_the_slot_for_their_run(self) -> None:
        sh = subprocess.run(["sh", "-c", 'wait-for-cpu && build-queue status --json > "$1"', "_", str(self.tmp / "sh.json")], env=self.env, cwd=self.tmp, timeout=30, check=False)
        self.assertEqual(sh.returncode, 0)
        held = cast("dict[str, list[dict[str, object]]]", json.loads((self.tmp / "sh.json").read_text(encoding="utf-8")))["held"]
        self.assertEqual((held[0]["mode"], held[0]["class"]), ("anchored", "build-queue"))
        self.wait_until(lambda: self.held() == [], what="the shell's slot to free")
        if shutil.which("just") is None:
            self.skipTest("just is not installed")
        (self.tmp / "justfile").write_text("_wait-cpu:\n    @wait-for-cpu\n\nci: _wait-cpu\n    build-queue status --json > just.json\n", encoding="utf-8")
        self.assertEqual(subprocess.run(["just", "ci"], env=self.env, cwd=self.tmp, capture_output=True, timeout=30, check=False).returncode, 0)
        held = cast("dict[str, list[dict[str, object]]]", json.loads((self.tmp / "just.json").read_text(encoding="utf-8")))["held"]
        self.assertEqual((held[0]["mode"], held[0]["class"]), ("anchored", "ci"))
        self.wait_until(lambda: self.held() == [], what="the just run's slot to free")

    def test_bare_call_claims_then_hands_over_or_expires(self) -> None:
        self.assertEqual(self.run_queue().returncode, 0)
        self.assertEqual(self.held()[0]["mode"], "claim")
        proc = self.run_queue("--max-wait", "3", "--fail-on-timeout", "--", "build-queue", "status", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(cast("dict[str, list[dict[str, object]]]", json.loads(proc.stdout))["held"][0]["mode"], "anchored")
        self.wait_until(lambda: self.held() == [], what="the handed-over slot to free")
        self.assertEqual(self.run_queue(extra={"BUILD_QUEUE_CLAIM_SECONDS": "0.15"}).returncode, 0)
        self.wait_until(lambda: self.held() == [], timeout=5, what="the claim to expire")

    def test_calls_sharing_one_anchor_never_wait_on_each_other(self) -> None:
        both = 'wait-for-cpu --max-wait 5 --fail-on-timeout & a=$!; wait-for-cpu --max-wait 5 --fail-on-timeout & b=$!; wait "$a" && wait "$b" && echo both-ok'
        for _ in range(3):
            proc = subprocess.run(["sh", "-c", both], env=self.env, cwd=self.tmp, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual((proc.returncode, proc.stdout), (0, "both-ok\n"), proc.stderr)
        if shutil.which("just") is None:
            self.skipTest("just is not installed")
        (self.tmp / "justfile").write_text("_wait-cpu:\n    @wait-for-cpu --max-wait 5 --fail-on-timeout\n\nci: _wait-cpu\n    just sub\n\nsub: _wait-cpu\n    echo sub-ran\n", encoding="utf-8")
        nested = subprocess.run(["just", "ci"], env=self.env, cwd=self.tmp, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((nested.returncode, "sub-ran" in nested.stdout), (0, True), nested.stderr)

    def test_ram_check_holds_head_and_line_until_no_slot_runs(self) -> None:
        self.config("[build_queue]\nslots = 2\ndefault_peak_gib = 8\n")
        (self.tmp / "meminfo").write_text(meminfo(6.0), encoding="utf-8")
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "estimates.json").write_text(json.dumps({"light|sh": [0.3]}), encoding="utf-8")
        holder = self.hold()
        alone = self.run_queue("--max-wait", "0.15", "--fail-on-timeout", "--", "sh", "-c", "true", extra={"AGENT_OPS_REPO": "light"})
        self.assertEqual(alone.returncode, 124)
        self.assertIn("RAM: need 0.3 GiB", alone.stderr)
        order = self.tmp / "order"
        heavy = self.start("--", "sh", "-c", 'echo heavy >> "$1"', "_", str(order), extra={"AGENT_OPS_REPO": "heavy"})
        self.wait_for_waiters(1)
        light = self.start("--", "sh", "-c", 'echo light >> "$1"', "_", str(order), extra={"AGENT_OPS_REPO": "light"})
        self.wait_for_waiters(2)
        self.assertEqual([w["estimate_gib"] for w in self.waiting()], [8.0, 0.33])
        self.assertEqual((len(self.held()), heavy.poll(), light.poll()), (1, None, None))
        self.assertEqual(self.release(holder), 0)
        self.assertEqual((heavy.wait(timeout=10), light.wait(timeout=10)), (0, 0))
        self.assertEqual(order.read_text(encoding="utf-8").split(), ["heavy", "light"])
