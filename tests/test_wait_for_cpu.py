from __future__ import annotations

import os
import subprocess

if __package__:
    from .queue_fixture import ROOT, SCRIPTS, QueueFixture
else:
    from queue_fixture import ROOT, SCRIPTS, QueueFixture


class WaitForCpuCliTests(QueueFixture):
    """The old wait-for-cpu flags and exit codes still work on top of the queue."""

    def test_help_and_invalid_args(self) -> None:
        help_proc = self.run_queue("--help")
        self.assertEqual((help_proc.returncode, "Usage: wait-for-cpu" in help_proc.stdout), (0, True))
        for bad in (("--unknown",), ("--threshold",), ("--threshold", "101"), ("--threshold", "-1"), ("--window", "0"), ("--poll", "0"), ("--max-wait", "-1"), ("--threshold", "abc")):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_queue(*bad).returncode, 2)

    def test_old_tuning_flags_parse_and_command_runs_with_its_status(self) -> None:
        proc = self.run_queue("--threshold=0", "--window", "15", "--poll=30", "--max-wait", "300", "--", "sh", "-c", 'printf "%s\\n" "$1"; exit 3', "_", "ok arg")
        self.assertEqual((proc.returncode, proc.stdout), (3, "ok arg\n"))
        bare_command = self.run_queue("sh", "-c", "echo first-word")
        self.assertEqual((bare_command.returncode, bare_command.stdout), (0, "first-word\n"))
        self.wait_until(lambda: self.held() == [], what="the command's slot to free")

    def test_damaged_config_names_the_fallback_and_still_runs(self) -> None:
        for name, slots, fallback in (
            ("host.toml", 1, "using 1 slot, 11 GiB per job, 4 GiB margin, no CPU gate"),
            ("agent-ops.toml", 3, "using no project priorities"),
        ):
            for damage in (b"slots = \xff\n", b"slots = [\n"):
                with self.subTest(name=name, damage=damage):
                    (self.tmp / name).write_bytes(damage)
                    proc = self.run_queue("--", "echo", "ran")
                    self.assertEqual((proc.returncode, proc.stdout), (0, "ran\n"), proc.stderr)
                    self.assertIn(f"wait-for-cpu: ignoring unreadable config {self.tmp / name}: ", proc.stderr)
                    self.assertIn(f"; {fallback}\n", proc.stderr)
                    self.assertEqual(self.status()["slots"], slots)
                    (self.tmp / name).unlink()

    def test_fail_on_timeout_exits_124_without_running(self) -> None:
        holder = self.hold()
        for args in (("--max-wait", "0.15"), ("--max-wait=0",)):
            with self.subTest(args=args):
                proc = self.run_queue(*args, "--fail-on-timeout", "--", "touch", str(self.tmp / "ran"))
                self.assertEqual(proc.returncode, 124)
                self.assertIn("(all 1 slots held); aborting", proc.stderr)
                self.assertFalse((self.tmp / "ran").exists())
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.release(holder), 0)

    def test_max_wait_without_fail_flag_never_runs_early(self) -> None:
        holder = self.hold()
        waiter = self.start("--max-wait", "0.1", "--", "touch", str(self.tmp / "ran"))
        with self.assertRaises(subprocess.TimeoutExpired):
            waiter.wait(timeout=0.35)
        self.assertFalse((self.tmp / "ran").exists())
        self.assertEqual(len(self.waiting()), 1)
        self.assertEqual(self.release(holder), 0)
        self.assertEqual(waiter.wait(timeout=10), 0)
        self.assertTrue((self.tmp / "ran").exists())

    def test_cpu_gate_from_flag_or_config(self) -> None:
        (self.tmp / "loadavg").write_text("9999.0 1.0 1.0 1/100 1\n", encoding="utf-8")
        hot = self.run_queue("--threshold", "50", "--max-wait", "0.1", "--fail-on-timeout", "--", "true")
        self.assertEqual(hot.returncode, 124)
        self.assertIn("CPU gate: load 9999.0", hot.stderr)
        self.config("[build_queue]\nslots = 1\ncpu_gate_pct = 50\n")
        self.assertEqual(self.run_queue("--max-wait", "0.1", "--fail-on-timeout", "--", "true").returncode, 124)
        self.assertEqual(self.run_queue("--threshold", "0", "--", "true").returncode, 0)
        (self.tmp / "loadavg").write_text("0.00 1.0 1.0 1/100 1\n", encoding="utf-8")
        self.assertEqual(self.run_queue("--", "true").returncode, 0)
        (self.tmp / "loadavg").unlink()
        broken = self.run_queue("--threshold", "50", "--", "true")
        self.assertEqual(broken.returncode, 1)
        self.assertIn("cannot read load average", broken.stderr)

    def test_status_text_and_json(self) -> None:
        holder = self.hold()
        waiter = self.start("--", "true", extra={"AGENT_OPS_REPO": "otherrepo"})
        self.wait_for_waiters(1)
        text = subprocess.run([str(SCRIPTS / "build-queue")], env=self.env, capture_output=True, text=True, check=True).stdout
        self.assertIn("1 of 1 slots held, 1 waiting", text)
        self.assertIn("slot 0: testrepo sh (normal)", text)
        self.assertIn("waiting 1: otherrepo true (normal, now normal)", text)
        self.assertIn('"waiting"', self.run_queue("--status", "--json").stdout)
        self.assertIn('"waiting"', subprocess.run([str(SCRIPTS / "build-queue"), "--json"], env=self.env, capture_output=True, text=True, check=True).stdout)
        held = self.held()[0]
        self.assertEqual((held["mode"], held["repo"], held["estimate_gib"]), ("anchored", "testrepo", 11.0))
        self.assertEqual(self.release(holder), 0)
        self.assertEqual(waiter.wait(timeout=10), 0)

    def test_no_queue_and_unwritable_state_run_unqueued(self) -> None:
        holder = self.hold()
        self.assertEqual(self.run_queue("--no-queue", "--", "sh", "-c", "exit 5").returncode, 5)
        blocked = self.tmp / "file"
        blocked.write_text("not a folder", encoding="utf-8")
        proc = self.run_queue("--", "sh", "-c", "exit 4", extra={"BUILD_QUEUE_STATE_DIR": str(blocked / "state")})
        self.assertEqual(proc.returncode, 4)
        self.assertIn("build queue unavailable", proc.stderr)
        self.assertEqual(self.release(holder), 0)

    def test_install_puts_the_queue_files_together(self) -> None:
        home = self.tmp / "home"
        env = os.environ | {"HOME": str(home), "XDG_DATA_HOME": str(self.tmp / "data")}
        installed = subprocess.run(["/bin/sh", str(ROOT / "install.sh"), "--host", "none"], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        dest = home / ".local/bin"
        for name in ("wait-for-cpu", "build-queue", "build_queue.py"):
            self.assertTrue(os.access(dest / name, os.X_OK), name)
        queue_help = subprocess.run([str(dest / "wait-for-cpu"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual((queue_help.returncode, "build queue" in queue_help.stdout), (0, True), queue_help.stderr)
        status = subprocess.run([str(dest / "build-queue")], env=self.env, capture_output=True, text=True, check=False)
        self.assertIn("0 of 1 slots held", status.stdout)
