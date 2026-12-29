"""List runtime paths under a home directory and where each one really points."""

from __future__ import annotations

import itertools
import json
import os
import re
import shlex
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlparse

from ..host import PROC

LINK_PLACES = (".config/omarchy/plugins", ".config/systemd/user", ".local/bin", ".claude/skills", ".agents/skills")
SHELLS = frozenset({"quickshell", "qs"})
EDITABLE_RE = re.compile(r'editable\s*=\s*"([^"]+)"')


def work_tree(path: Path, cache: dict[Path, Path | None]) -> Path | None:
    seen: list[Path] = []
    found: Path | None = None
    for parent in (path, *path.parents):
        if parent in cache:
            found = cache[parent]
            break
        seen.append(parent)
        if (parent / ".git").exists():
            found = parent
            break
    for parent in seen:
        cache[parent] = found
    return found


def field(obj: object, key: str) -> object:
    return cast("dict[str, object]", obj).get(key) if isinstance(obj, dict) else None


def link_findings(home: Path) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for place in LINK_PLACES:
        root = home / place
        if root.is_symlink():
            found.append((str(root), os.path.realpath(root), "symlink"))
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            for name in sorted(dirnames + filenames):
                entry = Path(dirpath) / name
                if entry.is_symlink():
                    found.append((str(entry), os.path.realpath(entry), "symlink"))
    return found


def exec_paths(line: str, home: Path) -> list[str]:
    """The absolute paths on an ExecStart= line, without systemd's prefix characters."""
    key, sep, value = line.strip().partition("=")
    if not sep or key.strip() != "ExecStart":
        return []
    try:
        words = shlex.split(value.replace("%h", str(home)))
    except ValueError:
        return []
    return [path for word in words if (path := word.lstrip("-@:+!")).startswith("/")]


def unit_findings(home: Path) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for unit in sorted((home / ".config/systemd/user").glob("*.service")):
        try:
            lines = unit.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        found.extend((str(unit), os.path.realpath(path), "unit ExecStart") for line in lines for path in exec_paths(line, home))
    return found


def uv_findings(home: Path) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for tool in sorted((home / ".local/share/uv/tools").glob("*/")):
        targets: set[str] = set()
        receipt = tool / "uv-receipt.toml"
        if receipt.is_file():
            targets.update(EDITABLE_RE.findall(receipt.read_text(encoding="utf-8", errors="replace")))
        for direct in tool.glob("lib/python*/site-packages/*.dist-info/direct_url.json"):
            try:
                data: object = json.loads(direct.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            url = field(data, "url")
            if field(field(data, "dir_info"), "editable") is True and isinstance(url, str) and url.startswith("file://"):
                targets.add(unquote(urlparse(url).path))
        found.extend((str(tool), os.path.realpath(target), "editable uv tool") for target in sorted(targets))
    return found


def path_findings() -> list[tuple[str, str, str]]:
    entries = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry.startswith("/")]
    return [(entry, os.path.realpath(entry), "PATH entry") for entry in entries]


def shell_findings() -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for proc in sorted(PROC.glob("[0-9]*")):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if Path(argv[0]).name not in SHELLS:
            continue
        for flag, value in itertools.pairwise(argv):
            if flag in ("-p", "--path"):
                found.append((value, os.path.realpath(value), f"quickshell process {proc.name}"))
    return found
