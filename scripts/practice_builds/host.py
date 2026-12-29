"""Host locations that more than one installed helper reads."""

from __future__ import annotations

import os
from pathlib import Path

PROC = Path("/proc")


def home_setting() -> str | None:
    """The HOME this process was given, which may be unset."""
    return os.environ.get("HOME")


def config_home() -> Path:
    """The user's config folder: XDG_CONFIG_HOME, else .config under HOME."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg)
    home = home_setting()
    return (Path(home) if home else Path.home()) / ".config"
