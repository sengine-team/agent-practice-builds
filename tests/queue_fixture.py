from __future__ import annotations

import contextlib
import io
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast, override
from unittest import mock

from scripts.practice_builds.queue_core.settings import load_settings
from scripts.practice_builds.queue_core.status import status_data

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
HOLD = 'while [ ! -e "$1" ]; do sleep 0.02; done'

Status = dict[str, object]


def meminfo(available_gib: float, total_gib: float = 64.0) -> str:
    return f"MemTotal: {int(total_gib * 1024 * 1024)} kB\nMemAvailable: {int(available_gib * 1024 * 1024)} kB\n"


@unittest.skipUnless(sys.platform.startswith("linux"), "the build queue reads /proc and runs only on Linux")
class QueueFixture(unittest.TestCase):
    """Runs scripts/wait-for-cpu against a private queue state folder with fast polling."""

    tmp: Path
    env: dict[str, str]
    procs: list[subprocess.Popen[str]]

    @override
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.procs = []
        self.addCleanup(self.stop_all)
        (self.tmp / "meminfo").write_text(meminfo(64.0), encoding="utf-8")
        (self.tmp / "loadavg").write_text("0.10 0.10 0.10 1/100 1\n", encoding="utf-8")
        self.config("[build_queue]\nslots = 1\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_OPS_", "BUILD_QUEUE_"))}
        self.env = env | {
            "PATH": f"{SCRIPTS}{os.pathsep}{env.get('PATH', '')}",
            "BUILD_QUEUE_STATE_DIR": str(self.tmp / "state"),
            "BUILD_QUEUE_CONFIG": str(self.tmp / "host.toml"),
            "BUILD_QUEUE_PRIORITY_CONFIG": str(self.tmp / "agent-ops.toml"),
            "BUILD_QUEUE_MEMINFO": str(self.tmp / "meminfo"),
            "BUILD_QUEUE_LOADAVG": str(self.tmp / "loadavg"),
            "BUILD_QUEUE_POLL": "0.02",
            "BUILD_QUEUE_CLAIM_SECONDS": "30",
            "AGENT_OPS_REPO": "testrepo",
        }

    def config(self, text: str) -> None:
        (self.tmp / "host.toml").write_text(text, encoding="utf-8")

    @property
    def state(self) -> Path:
        return self.tmp / "state"

    def stop_all(self) -> None:
        for name in ("release", "release2"):
            (self.tmp / name).touch()
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
        for slot in self.held():
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(cast("int", slot["holder_pid"]), signal.SIGTERM)
        self.wait_until(lambda: self.held() == [], what="every holder to exit before cleanup")

    def run_queue(self, *args: str, extra: Mapping[str, str] | None = None, cwd: Path | None = None, timeout: float = 30) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(SCRIPTS / "wait-for-cpu"), *args], env=self.env | dict(extra or {}), cwd=cwd or self.tmp, capture_output=True, text=True, timeout=timeout, check=False)

    def start(self, *args: str, extra: Mapping[str, str] | None = None) -> subprocess.Popen[str]:
        proc = subprocess.Popen([str(SCRIPTS / "wait-for-cpu"), *args], env=self.env | dict(extra or {}), cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(proc)
        return proc

    def status(self) -> Status:
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stderr(io.StringIO()):
            return status_data(load_settings())

    def held(self) -> list[Status]:
        return cast("list[Status]", self.status()["held"])

    def waiting(self) -> list[Status]:
        return cast("list[Status]", self.status()["waiting"])

    def wait_until(self, check: Callable[[], bool], timeout: float = 10.0, what: str = "condition") -> None:
        deadline = time.monotonic() + timeout
        pause = threading.Event()
        while not check():
            if time.monotonic() > deadline:
                self.fail(f"timed out waiting for {what}")
            pause.wait(0.01)

    def hold(self, release: str = "release", extra: Mapping[str, str] | None = None) -> subprocess.Popen[str]:
        """Take a slot with a command that runs until the named file exists."""
        before = len(self.held())
        proc = self.start("--", "sh", "-c", HOLD, "_", str(self.tmp / release), extra=extra)
        self.wait_until(lambda: len(self.held()) > before, what="the slot to be held")
        return proc

    def release(self, proc: subprocess.Popen[str], name: str = "release") -> int:
        (self.tmp / name).touch()
        return proc.wait(timeout=30)

    def wait_for_waiters(self, count: int) -> None:
        self.wait_until(lambda: len(self.waiting()) == count, what=f"{count} waiters")
