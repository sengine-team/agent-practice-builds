"""Read clean-scratch settings from optional host.toml and environment fallbacks."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..host import config_home
from .host_toml import as_float, parse_host_toml, resolve_dir, watermark
from .policy import (
    DEFAULT_FAST_DESCEND,
    DEFAULT_FAST_SKIP,
    CleanError,
    Layout,
    as_names,
    validate_allow,
)

if TYPE_CHECKING:
    from pathlib import Path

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
    return explicit if explicit is not None else config_home() / "agent-practice" / "host.toml"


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
        DEFAULT_FAST_SKIP + as_names(fast.get("skip"), "fast_tmp.skip"),
        DEFAULT_FAST_DESCEND + as_names(fast.get("descend"), "fast_tmp.descend"),
        validate_allow(as_names(fast.get("allow"), "fast_tmp.allow"), "fast_tmp.allow"),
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
