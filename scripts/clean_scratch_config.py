"""Read clean-scratch settings from optional host.toml and environment fallbacks."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

if __package__:
    from . import clean_scratch_policy as _policy
    from .clean_scratch_policy import CleanError, Layout
else:
    import clean_scratch_policy as _policy
    from clean_scratch_policy import CleanError, Layout

DEFAULT_FAST_AGE_HOURS = 24.0
DEFAULT_DISK_AGE_DAYS = 14.0


@dataclass(frozen=True, slots=True)
class FastTmp:
    path: Path | None
    byte_watermark_pct: float | None
    inode_watermark_pct: float | None
    max_age_hours: float
    layout: Layout = field(default_factory=Layout)


@dataclass(frozen=True, slots=True)
class DiskScratch:
    path: Path | None
    max_age_days: float
    max_size_gb: float | None


@dataclass(frozen=True, slots=True)
class Settings:
    fast_tmp: FastTmp
    disk_scratch: DiskScratch


def config_file(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    xdg = os.environ.get("XDG_CONFIG_HOME")
    home = os.environ.get("HOME")
    base = Path(xdg) if xdg else (Path(home) if home else Path.home()) / ".config"
    return base / "agent-practice" / "host.toml"


def parse_host_toml(text: str) -> dict[str, dict[str, str]]:
    tables: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            if (single := current.replace(" ", "")) in {"[fast_tmp]", "[disk_scratch]"}:
                raise CleanError(f"host.toml lists [{single}]; only one {single} table is supported")
            tables.setdefault(current, {})
            continue
        if "=" not in line:
            raise CleanError(f"invalid host.toml line: {raw}")
        key, _, value = line.partition("=")
        name, val = key.strip(), value.strip()
        if not name or not val or not all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in name):
            raise CleanError(f"invalid host.toml line: {raw}")
        if current is None:
            if name in {"fast_tmp", "disk_scratch"}:
                raise CleanError(f"invalid host.toml line: {raw}")
            continue
        tables[current][name] = val.strip('"').strip("'")
    return tables


def as_float(raw: str | None, name: str) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise CleanError(f"{name} must be a number: {raw}") from exc
    if not math.isfinite(value) or value < 0:
        raise CleanError(f"{name} must be finite and >= 0: {raw}")
    return value


def watermark(table: dict[str, str], key: str) -> float | None:
    """Read an explicit eviction watermark; warn_*_pct keys are spill warnings and never count."""
    value = as_float(table.get(key), f"fast_tmp.{key}")
    if value is not None and value > 100:
        raise CleanError(f"fast_tmp.{key} must be <= 100")
    return value


def resolve_dir(raw: str | None, label: str) -> Path | None:
    if raw is None or raw == "":
        return None
    path = Path(raw).expanduser()
    try:
        accessible = path.is_dir()
    except OSError as exc:
        raise CleanError(f"{label} is not an accessible directory: {raw}") from exc
    if not accessible:
        raise CleanError(f"{label} is not an accessible directory: {raw}")
    return path.resolve()


def env_dir(name: str) -> Path | None:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return None
    return resolve_dir(raw, name)


def load_settings(path: Path) -> Settings:
    tables: dict[str, dict[str, str]] = {}
    try:
        present = path.is_file()
    except OSError as exc:
        raise CleanError(f"cannot read {path}: {exc}") from exc
    if present:
        try:
            tables = parse_host_toml(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            raise CleanError(f"cannot read {path}: {exc}") from exc
    fast = tables.get("fast_tmp", {})
    disk = tables.get("disk_scratch", {})
    fast_path = resolve_dir(fast.get("path"), "fast_tmp.path") if "path" in fast else env_dir("TMPDIR")
    disk_path = (
        resolve_dir(disk.get("path"), "disk_scratch.path")
        if "path" in disk
        else env_dir("BUILD_SCRATCH_ROOT")
    )
    layout = Layout(
        _policy.DEFAULT_FAST_SKIP + _policy.as_names(fast.get("skip"), "fast_tmp.skip"),
        _policy.DEFAULT_FAST_DESCEND + _policy.as_names(fast.get("descend"), "fast_tmp.descend"),
        _policy.validate_allow(_policy.as_names(fast.get("allow"), "fast_tmp.allow"), "fast_tmp.allow"),
    )
    age_hours = as_float(fast.get("max_age_hours"), "fast_tmp.max_age_hours")
    age_days = as_float(disk.get("max_age_days"), "disk_scratch.max_age_days")
    return Settings(
        FastTmp(
            fast_path,
            watermark(fast, "byte_watermark_pct"),
            watermark(fast, "inode_watermark_pct"),
            DEFAULT_FAST_AGE_HOURS if age_hours is None else age_hours,
            layout,
        ),
        DiskScratch(
            disk_path,
            DEFAULT_DISK_AGE_DAYS if age_days is None else age_days,
            as_float(disk.get("max_size_gb"), "disk_scratch.max_size_gb"),
        ),
    )
