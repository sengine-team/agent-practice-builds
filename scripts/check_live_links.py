#!/usr/bin/env python3
"""Report live runtime paths that load code straight from a git work tree."""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlparse

LINK_PLACES = (".config/omarchy/plugins", ".config/systemd/user", ".local/bin", ".claude/skills", ".agents/skills")
SHELLS = frozenset({"quickshell", "qs"})
EDITABLE_RE = re.compile(r'editable\s*=\s*"([^"]+)"')


class UsageError(Exception):
    """A directory, repo or allow file could not be used."""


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


def unit_findings(home: Path) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for unit in sorted((home / ".config/systemd/user").glob("*.service")):
        try:
            lines = unit.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, value = line.strip().partition("=")
            if not sep or key.strip() != "ExecStart":
                continue
            try:
                words = shlex.split(value.replace("%h", str(home)))
            except ValueError:
                continue
            for word in words:
                word = word.lstrip("-@:+!")
                if word.startswith("/"):
                    found.append((str(unit), os.path.realpath(word), "unit ExecStart"))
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
    for proc in sorted(Path("/proc").glob("[0-9]*")):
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


def load_allow(path: Path) -> dict[str, str]:
    if sys.version_info < (3, 11):
        raise UsageError("reading an allow file needs Python 3.11 or newer")
    import tomllib

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise UsageError(f"cannot read allow file {path}: {exc}") from exc
    allowed: dict[str, str] = {}
    for key, entry in data.items():
        reason = field(entry, "reason")
        if not key.startswith("/") or not isinstance(reason, str) or not reason.strip():
            raise UsageError(f"allow file {path}: entry {key!r} needs an absolute path key and a reason")
        allowed[key] = reason
    return allowed


def default_allow(real_home: str) -> Path | None:
    config = os.environ.get("XDG_CONFIG_HOME") or f"{real_home}/.config"
    path = Path(config) / "agent-practice/live-links-allow.toml"
    return path if path.is_file() else None


def report(found: list[tuple[str, str, str]], repo: Path | None, allowed: dict[str, str]) -> list[str]:
    cache: dict[Path, Path | None] = {}
    lines: list[str] = []
    for runtime, target, kind in found:
        in_scope = repo is None or Path(target).is_relative_to(repo)
        line = f"{runtime} -> {target} ({kind})"
        if in_scope and runtime not in allowed and line not in lines and work_tree(Path(target), cache) is not None:
            lines.append(line)
    return lines


def check_home(home: Path, repo: Path | None, allow_file: Path | None) -> list[str]:
    for path in (home, repo):
        if path is not None and not path.is_dir():
            raise UsageError(f"not a directory: {path}")
    real_home = os.environ.get("HOME")
    is_real = real_home is not None and Path(real_home).resolve() == home.resolve()
    if allow_file is None and real_home is not None and is_real:
        allow_file = default_allow(real_home)
    allowed = load_allow(allow_file) if allow_file is not None else {}
    found = link_findings(home) + unit_findings(home) + uv_findings(home)
    if is_real:
        found += path_findings() + shell_findings()
    return report(found, repo, allowed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check-live-links", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    home = sub.add_parser("home", help="check a home directory for runtime paths inside git work trees")
    home.add_argument("dir", type=Path)
    home.add_argument("--repo", type=Path, help="report only targets inside this repo")
    home.add_argument("--allow-file", type=Path, help="TOML file of excused runtime paths, each with a reason")
    args = parser.parse_args(argv)
    repo: Path | None = args.repo.resolve() if args.repo else None
    try:
        lines = check_home(args.dir.absolute(), repo, args.allow_file)
    except UsageError as exc:
        print(f"check-live-links: {exc}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    raise SystemExit(main())
