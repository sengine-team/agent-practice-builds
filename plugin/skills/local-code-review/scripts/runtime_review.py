"""Scope runtime expert review and check evidence before handing it to a reviewer."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple

if __package__:
    from .runtime_evidence import SURFACE_FILES, evidence_problems, read_record
else:
    from runtime_evidence import SURFACE_FILES, evidence_problems, read_record


class SurfaceMatch(NamedTuple):
    feature: str
    surface: str
    paths: list[str]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
    ).stdout


def frontmatter_lines(text: str) -> list[str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return []
    return lines[1 : lines.index("---", 1)]


def frontmatter(text: str) -> dict[str, str | list[str]]:
    fields: dict[str, str | list[str]] = {}
    active_list: list[str] | None = None
    for line in frontmatter_lines(text):
        if active_list is not None and line.lstrip().startswith("- "):
            active_list.append(line.lstrip()[2:])
            continue
        active_list = None
        key, sep, value = line.partition(":")
        if not sep or key not in {"kind", "surfaces", "source_paths"}:
            continue
        if key in fields:
            raise ValueError(f"duplicate frontmatter field {key}")
        if value.strip():
            fields[key] = value.strip()
        else:
            active_list = fields[key] = []
    return fields


def list_field(fields: dict[str, str | list[str]], key: str) -> list[str]:
    value = fields[key]
    if isinstance(value, str):
        if not (value.startswith("[") and value.endswith("]")):
            raise ValueError(f"{key} must be a list")
        value = value[1:-1].split(",")
    items = [item.strip().strip("'\"") for item in value]
    if not items or not all(items):
        raise ValueError(f"{key} must be a nonempty list")
    return items


def matches_at(repo: Path, sha: str, changed: list[str]) -> list[SurfaceMatch]:
    matches: list[SurfaceMatch] = []
    files = git(
        repo, "ls-tree", "-rz", "--name-only", sha, "--", "docs/features/"
    ).split("\0")
    for name in files:
        if not name.endswith(".md"):
            continue
        try:
            fields = frontmatter(git(repo, "show", f"{sha}:{name}"))
            if fields.get("kind") != "feature":
                continue
            patterns = (
                list_field(fields, "source_paths") if "source_paths" in fields else []
            )
            paths = [
                path
                for path in changed
                if path == name
                or any(fnmatchcase(path, pattern) for pattern in patterns)
            ]
            if paths:
                surfaces = (
                    list_field(fields, "surfaces")
                    if "surfaces" in fields
                    else ["unspecified"]
                )
                matches.extend(
                    SurfaceMatch(name, surface, paths) for surface in surfaces
                )
        except ValueError as exc:
            raise ValueError(f"{sha}:{name}: {exc}") from exc
    return matches


def scope(repo: Path, base: str, target: str) -> dict[str, object]:
    base_sha = git(
        repo, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
    ).strip()
    target_sha = git(
        repo, "rev-parse", "--verify", "--end-of-options", f"{target}^{{commit}}"
    ).strip()
    merge_base = git(repo, "merge-base", base_sha, target_sha).strip()
    changed = sorted(
        git(
            repo,
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            merge_base,
            target_sha,
            "--",
        ).split("\0")[:-1]
    )
    hits: dict[tuple[str, str], set[str]] = {}
    covered: set[str] = set()
    if changed:
        for sha in (merge_base, target_sha):
            for feature, surface, paths in matches_at(repo, sha, changed):
                hits.setdefault((feature, surface), set()).update(paths)
                covered.update(paths)
    return {
        "merge_base": merge_base,
        "target": target_sha,
        "changed_surfaces": [
            {"feature": feature, "surface": surface, "paths": sorted(paths)}
            for (feature, surface), paths in sorted(hits.items())
        ],
        "unmapped_paths": sorted(set(changed) - covered),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scope_parser = commands.add_parser(
        "scope", help="Map a committed change to documented surfaces"
    )
    scope_parser.add_argument("--repo", type=Path, default=Path.cwd())
    scope_parser.add_argument("--base", required=True)
    scope_parser.add_argument("--target", default="HEAD")
    verify_parser = commands.add_parser(
        "verify", help="Check one captured journey bundle"
    )
    verify_parser.add_argument("bundle", type=Path)
    verify_parser.add_argument("--surface", choices=tuple(SURFACE_FILES), required=True)
    verify_parser.add_argument(
        "--scope", type=Path, required=True, help="JSON output from scope"
    )
    args = parser.parse_args()
    try:
        if args.command == "scope":
            print(json.dumps(scope(args.repo, args.base, args.target), indent=2))
            return 0
        revision = read_record(args.scope).get("target")
        if not isinstance(revision, str) or not re.fullmatch(
            r"[0-9a-f]{40}|[0-9a-f]{64}", revision
        ):
            raise ValueError("scope: target must be a full Git SHA")
        problems = evidence_problems(args.bundle, args.surface, revision)
    except subprocess.CalledProcessError as exc:
        print(exc.stderr.strip() or str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(f"Evidence ready for expert review: {args.surface} {revision} {args.bundle}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
