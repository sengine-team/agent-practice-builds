"""Queue settings, and the memory and load readings the queue decides on."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .state_files import as_obj, get_int, get_num

if TYPE_CHECKING:

    from .state_files import JsonObj

KIB_PER_GIB = 1024 * 1024
MIN_ESTIMATE_GIB = 0.25
IDLE_ANCHOR_SECONDS = 300.0
DEFAULT_SLOTS = 3
DEFAULT_PEAK_GIB = 11.0
DEFAULT_MARGIN_GIB = 4.0
# A damaged host.toml may have asked for fewer slots than the default, so allow only one.
DAMAGED_HOST: JsonObj = {"build_queue": {"slots": 1}}
DAMAGED_HOST_TEXT = f"using 1 slot, {DEFAULT_PEAK_GIB:g} GiB per job, {DEFAULT_MARGIN_GIB:g} GiB margin, no CPU gate"


class QueueUnavailableError(Exception):
    """The state folder or /proc cannot be used, so the call runs unqueued."""


class LoadUnreadableError(Exception):
    """The CPU gate is on and the load average cannot be read."""


@dataclass(frozen=True)
class Settings:
    state: Path
    slots: int
    default_peak_gib: float
    margin_gib: float
    cpu_gate_pct: float
    poll: float
    claim_seconds: float
    idle_anchor_seconds: float
    meminfo: Path
    loadavg: Path
    priority_config: Path


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else default


def xdg(name: str, fallback: str) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else Path.home() / fallback


def load_toml(path: Path, fallback: JsonObj, fallback_text: str) -> JsonObj:
    """Read a config file. A damaged one must not stop a build, so use the fallback and say so."""
    if sys.version_info < (3, 11):
        return {}
    import tomllib

    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"wait-for-cpu: ignoring unreadable config {path}: {exc}; {fallback_text}", file=sys.stderr)
        return fallback


def fmt_secs(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{s % 3600 // 60:02d}m"


def load_settings() -> Settings:
    host = load_toml(env_path("BUILD_QUEUE_CONFIG", xdg("XDG_CONFIG_HOME", ".config") / "agent-practice" / "host.toml"), DAMAGED_HOST, DAMAGED_HOST_TEXT)
    table = as_obj(host.get("build_queue")) or {}
    return Settings(
        state=env_path("BUILD_QUEUE_STATE_DIR", xdg("XDG_STATE_HOME", ".local/state") / "build-queue"),
        slots=max(1, get_int(table, "slots", DEFAULT_SLOTS)),
        default_peak_gib=max(MIN_ESTIMATE_GIB, get_num(table, "default_peak_gib", DEFAULT_PEAK_GIB)),
        margin_gib=max(0.0, get_num(table, "margin_gib", DEFAULT_MARGIN_GIB)),
        cpu_gate_pct=min(100.0, max(0.0, get_num(table, "cpu_gate_pct", 0.0))),
        poll=max(0.01, float(os.environ.get("BUILD_QUEUE_POLL", "2"))),
        claim_seconds=max(0.0, float(os.environ.get("BUILD_QUEUE_CLAIM_SECONDS", "60"))),
        idle_anchor_seconds=max(0.1, float(os.environ.get("BUILD_QUEUE_IDLE_ANCHOR_SECONDS", get_num(table, "idle_anchor_seconds", IDLE_ANCHOR_SECONDS)))),
        meminfo=env_path("BUILD_QUEUE_MEMINFO", Path("/proc/meminfo")),
        loadavg=env_path("BUILD_QUEUE_LOADAVG", Path("/proc/loadavg")),
        priority_config=env_path("BUILD_QUEUE_PRIORITY_CONFIG", xdg("XDG_CONFIG_HOME", ".config") / "agent-ops" / "config.toml"),
    )


def meminfo_gib(path: Path) -> tuple[float, float] | None:
    """Return (MemAvailable, MemTotal) in GiB, or None when unreadable."""
    values: dict[str, float] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            name, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                values[name] = int(parts[0]) / KIB_PER_GIB
    except OSError:
        return None
    if "MemAvailable" not in values or "MemTotal" not in values:
        return None
    return values["MemAvailable"], values["MemTotal"]


def cpu_gate_reason(settings: Settings, threshold: float) -> str | None:
    if threshold <= 0:
        return None
    try:
        load = float(settings.loadavg.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError) as exc:
        raise LoadUnreadableError(f"cannot read load average from {settings.loadavg}") from exc
    limit = threshold / 100 * (os.cpu_count() or 1)
    return None if load < limit else f"CPU gate: load {load:.1f} >= {limit:.1f}"
