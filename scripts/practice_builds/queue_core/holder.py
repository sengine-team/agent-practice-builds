"""The detached process that keeps a slot while its anchor lives."""

from __future__ import annotations

import contextlib
import os
import select
import time
from typing import TYPE_CHECKING

from .estimates import record_peak
from .heavy_lane import cleanup_heavy_json, heavy_release_requested
from .processes import alive, descendants, tree_anon_gib
from .slots import anchor_key
from .state_files import get_int, get_num, get_str, load_json, write_json

if TYPE_CHECKING:
    from pathlib import Path

    from .settings import Settings
    from .state_files import JsonObj


class Holder:
    """A detached child that keeps the slot lock while its anchor lives, or while a bare claim lasts."""

    def __init__(self, settings: Settings, slot: int, record: JsonObj, heavy: bool = False) -> None:
        self.settings: Settings = settings
        self.slot: int = slot
        self.record: JsonObj = record
        self.heavy: bool = heavy
        self.pidfd: int | None = None
        self.peak: float = 0.0
        self.idle_since: float | None = None
        self.json_path: Path = settings.state / f"slot-{slot}.json"

    def adopt(self, pid: int, start: int) -> bool:
        if self.pidfd is not None:
            os.close(self.pidfd)
            self.pidfd = None
        with contextlib.suppress(OSError, AttributeError):
            self.pidfd = os.pidfd_open(pid)
        return alive((pid, start))

    def anchor_wait(self) -> bool:
        """Wait up to one poll; return False once the anchor has exited."""
        key = anchor_key(self.record, "anchor")
        if self.pidfd is not None:
            ready, _, _ = select.select([self.pidfd], [], [], self.settings.poll)
            return not ready and alive(key)
        time.sleep(self.settings.poll)
        return alive(key)

    def claim_wait(self) -> bool:
        """Watch a bare claim; return False when it expires or its owner exits."""
        request = self.settings.state / f"slot-{self.slot}.takeover.json"
        data = load_json(request)
        if data is not None:
            request.unlink(missing_ok=True)
            key = anchor_key(data, "anchor")
            if data.pop("target_holder", None) == os.getpid() and self.adopt(*key):
                self.record.update(data)
                self.record["mode"] = "anchored"
                write_json(self.json_path, self.record)
            return True
        if time.time() >= get_num(self.record, "claim_until") or not alive(anchor_key(self.record, "claim")):
            return False
        time.sleep(min(0.05, self.settings.poll))
        return True

    def release_requested(self) -> bool:
        """Consume a release request only when it names this exact holder process."""
        if self.heavy and heavy_release_requested(self.settings.state, os.getpid(), get_int(self.record, "holder_start")):
            return True
        request = self.settings.state / f"slot-{self.slot}.release.json"
        data = load_json(request)
        if data is None:
            return False
        if get_int(data, "holder") != os.getpid() or get_int(data, "holder_start") != get_int(self.record, "holder_start"):
            return False
        request.unlink(missing_ok=True)
        return True

    def anchor_idle(self) -> bool:
        """Return true after the anchor has had no work descendants for the configured grace period."""
        if descendants(get_int(self.record, "anchor_pid"), os.getpid()):
            self.idle_since = None
            return False
        now = time.monotonic()
        if self.idle_since is None:
            self.idle_since = now
            return False
        return now - self.idle_since >= self.settings.idle_anchor_seconds

    def record_memory(self) -> None:
        """Measure the anchor's tree, publish a changed reading and keep the peak."""
        rss = tree_anon_gib(get_int(self.record, "anchor_pid"), os.getpid())
        if abs(rss - get_num(self.record, "rss_gib")) >= 0.05:
            self.record["rss_gib"] = round(rss, 3)
            write_json(self.json_path, self.record)
        self.peak = max(self.peak, rss)

    def run(self) -> None:
        if get_str(self.record, "mode") == "anchored" and not self.adopt(*anchor_key(self.record, "anchor")):
            return
        while not self.release_requested():
            if get_str(self.record, "mode") == "claim":
                if not self.claim_wait():
                    return
                continue
            if not self.anchor_wait():
                self.save_peak()
                return
            self.record_memory()
            if self.anchor_idle():
                self.save_peak()
                return

    def save_peak(self) -> None:
        if self.peak > 0:
            record_peak(self.settings, get_str(self.record, "key"), self.peak)

    def finish(self) -> None:
        data = load_json(self.json_path) or {}
        if get_int(data, "holder") == os.getpid():
            self.json_path.unlink(missing_ok=True)
        if self.heavy:
            cleanup_heavy_json(self.settings.state, os.getpid())
