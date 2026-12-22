"""Layout rules, allow-list validation, and /tmp broad-apply guard for clean-scratch."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

DEFAULT_FAST_SKIP = ("agent-ops",)
DEFAULT_FAST_DESCEND = ("pytest-of-*", "aoci", "apd-ci")


class CleanError(Exception):
    """A configured path, host.toml file, or safety guard prevented cleanup."""


@dataclass(frozen=True, slots=True)
class Layout:
    """Child names a root leaves alone, shared child roots it descends, and optional allow-list."""

    skip: tuple[str, ...] = ()
    descend: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()


def as_names(raw: str | None, name: str) -> tuple[str, ...]:
    if raw is None or raw == "":
        return ()
    if not (raw.startswith("[") and raw.endswith("]")):
        raise CleanError(f"{name} must be a list of names: {raw}")
    names = [part.strip().strip('"').strip("'") for part in raw[1:-1].split(",")]
    return tuple(part for part in names if part)


def validate_allow(patterns: tuple[str, ...], name: str) -> tuple[str, ...]:
    for pattern in patterns:
        if not pattern.strip("*?") or "/" in pattern or "\\" in pattern:
            raise CleanError(f"{name} pattern is too broad or invalid: {pattern}")
    return patterns


def matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def shared_root(path: Path, layout: Layout, is_owned: Callable[[Path], bool]) -> bool:
    if not matches(path.name, layout.descend):
        return False
    try:
        return path.is_dir() and not path.is_symlink() and is_owned(path)
    except OSError:
        return False
