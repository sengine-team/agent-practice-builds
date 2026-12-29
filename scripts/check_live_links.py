#!/usr/bin/env python3
"""Report live runtime paths that load code straight from a git work tree."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__:
    from .practice_builds.host import config_home, home_setting
    from .practice_builds.live_links.targets import (
        field,
        link_findings,
        path_findings,
        shell_findings,
        unit_findings,
        uv_findings,
        work_tree,
    )
else:
    from practice_builds.host import config_home, home_setting
    from practice_builds.live_links.targets import (
        field,
        link_findings,
        path_findings,
        shell_findings,
        unit_findings,
        uv_findings,
        work_tree,
    )


class UsageError(Exception):
    """A directory, repo or allow file could not be used."""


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


def default_allow() -> Path | None:
    path = config_home() / "agent-practice/live-links-allow.toml"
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
    real_home = home_setting()
    is_real = real_home is not None and Path(real_home).resolve() == home.resolve()
    if allow_file is None and is_real:
        allow_file = default_allow()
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
