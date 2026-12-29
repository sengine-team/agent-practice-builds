"""Parse flat TOML tables with tomllib, or with the fallback before Python 3.11."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, cast

from .errors import SidecarError
from .toml_values import parse_toml_value, strip_toml_comment

if TYPE_CHECKING:
    from pathlib import Path

    TomlScalar = str | tuple[str, ...]
    TomlMap = dict[str, TomlScalar]


def _normalize_toml_value(value: object) -> TomlScalar | None:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        raw_items = cast("list[object]", value)
        strings: list[str] = []
        for item in raw_items:
            if not isinstance(item, str):
                return None
            strings.append(item)
        return tuple(strings)
    return None


def _flatten_tomllib(data: dict[object, object], prefix: str, top: TomlMap, tables: dict[str, TomlMap]) -> None:
    target = top if not prefix else tables.setdefault(prefix, {})
    for key, value in data.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, dict):
            sub_prefix = f"{prefix}.{key}" if prefix else key
            _flatten_tomllib(cast("dict[object, object]", value), sub_prefix, top, tables)
        elif (norm := _normalize_toml_value(value)) is not None:
            target[key] = norm


def _parse_with_tomllib(text: str, source: Path) -> tuple[TomlMap, dict[str, TomlMap]] | None:
    try:
        tomllib_mod = importlib.import_module("tomllib")
    except ModuleNotFoundError:
        return None
    loads = getattr(tomllib_mod, "loads", None)
    if not callable(loads):
        return None
    try:
        raw: object = loads(text)
    except Exception as exc:
        raise SidecarError(f"invalid TOML in {source}: {exc}") from exc
    if not isinstance(raw, dict):
        raise SidecarError(f"invalid TOML root in {source}")
    top: TomlMap = {}
    tables: dict[str, TomlMap] = {}
    _flatten_tomllib(cast("dict[object, object]", raw), "", top, tables)
    return top, tables


def _join_logical_lines(text: str) -> list[str]:
    joined: list[str] = []
    pending = ""
    bracket_depth = 0
    for raw_line in text.splitlines():
        line = strip_toml_comment(raw_line).strip()
        if not line:
            continue
        pending = f"{pending} {line}" if bracket_depth > 0 else line
        bracket_depth += line.count("[") - line.count("]")
        if bracket_depth <= 0:
            joined.append(pending)
            pending, bracket_depth = "", 0
    if pending:
        joined.append(pending)
    return joined


def _parse_entry(line: str, source: Path, strict: bool) -> tuple[str, TomlScalar] | None:
    """Read one `key = value` line; without strict, a line the hook does not need may be malformed."""
    if "=" not in line:
        if strict:
            raise SidecarError(f"invalid TOML line in {source}: {line!r}")
        return None
    raw_key, raw_value = line.split("=", 1)
    key, value = raw_key.strip().strip('"').strip("'"), raw_value.strip()
    if not value.startswith(('"', "'", "[")):
        if key == "app_root":
            raise SidecarError(f"expected quoted string for app_root in {source}: {value!r}")
        return None
    try:
        return key, parse_toml_value(value, source)
    except SidecarError:
        if strict or key in {"app_root", "repo", "dir", "test_paths"}:
            raise
        return None


def parse_simple_toml(text: str, source: Path, *, strict: bool = False) -> tuple[TomlMap, dict[str, TomlMap]]:
    """Parse flat keys and [table] sections from a TOML file (uses tomllib on 3.11+)."""
    parsed = _parse_with_tomllib(text, source)
    if parsed is not None:
        return parsed
    top: TomlMap = {}
    tables: dict[str, TomlMap] = {}
    current: TomlMap = top
    for line in _join_logical_lines(text):
        if line.startswith("[") and line.endswith("]"):
            header = line[1:-1].strip()
            current = {} if not header or header.startswith("[") else tables.setdefault(header, {})
        elif (entry := _parse_entry(line, source, strict)) is not None:
            current[entry[0]] = entry[1]
    return top, tables
