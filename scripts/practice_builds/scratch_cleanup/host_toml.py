"""Parse host.toml text and check the values read from it."""

from __future__ import annotations

import math
from pathlib import Path

from .policy import CleanError


def table_header(line: str) -> str | None:
    """Return the table a [header] line opens, or None for any other line."""
    if not (line.startswith("[") and line.endswith("]")):
        return None
    name = line[1:-1].strip()
    if (single := "".join(name.split())) in {"[fast_tmp]", "[disk_scratch]"}:
        raise CleanError(f"host.toml lists [{single}]; only one {single} table is supported")
    return name


def setting(line: str, raw: str) -> tuple[str, str]:
    """Split one `name = value` line; raw is the line as written, for the error."""
    key, _, value = line.partition("=")
    name, val = key.strip(), value.strip()
    if not name or not val or not all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in name):
        raise CleanError(f"invalid host.toml line: {raw}")
    return name, val.strip('"').strip("'")


def parse_host_toml(text: str) -> dict[str, dict[str, str]]:
    tables: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if (header := table_header(line)) is not None:
            current = header
            tables.setdefault(current, {})
            continue
        name, value = setting(line, raw)
        if current is not None:
            tables[current][name] = value
        elif name in {"fast_tmp", "disk_scratch"}:
            raise CleanError(f"invalid host.toml line: {raw}")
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
