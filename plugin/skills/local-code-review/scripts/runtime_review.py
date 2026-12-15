"""Scope runtime expert review and check evidence before handing it to a reviewer."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple, TypeGuard

COMMON_FILES = ("journey.txt", "outcome.txt", "runtime.log")
SURFACE_FILES = {
    "desktop": ("start.png", "result.png", "adjacent.png"),
    "web": ("start.png", "result.png", "console.log", "network.log"),
    "tui": ("start.txt", "result.txt", "keys.txt"),
    "cli": ("commands.txt", "help.txt", "error.txt", "sibling.txt"),
    "mcp": (
        "requests.jsonl",
        "responses.jsonl",
        "discovery.txt",
        "error.txt",
        "sibling.txt",
    ),
    "other": ("interaction.txt",),
}
HEALTH_FIELDS = ("uncaught_errors", "crashes", "unexpected_exits")
FATAL_LOG_LINE = re.compile(
    r"^\s*(?:Traceback \(most recent call last\):|Uncaught\b|Segmentation fault\b|"
    r"Fatal Python error:|thread '.*' panicked at\b)",
    re.MULTILINE,
)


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


def frontmatter(text: str) -> dict[str, str | list[str]]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    fields: dict[str, str | list[str]] = {}
    active_list: list[str] | None = None
    for line in lines[1 : lines.index("---", 1)]:
        if active_list is not None and line.lstrip().startswith("- "):
            active_list.append(line.lstrip()[2:])
            continue
        active_list = None
        key, sep, value = line.partition(":")
        if sep and key in {"kind", "surfaces", "source_paths"}:
            if key in fields:
                raise ValueError(f"duplicate frontmatter field {key}")
            if value.strip():
                fields[key] = value.strip()
            else:
                active_list = []
                fields[key] = active_list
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


def artifact_problem(path: Path) -> str | None:
    if path.is_symlink() or not path.is_file():
        return f"{path.name}: expected a regular file"
    if path.suffix == ".png":
        with path.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n" or not stream.read(1):
                return f"{path.name}: expected a nonempty PNG capture"
        return None
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        return f"{path.name}: expected nonempty text"
    if path.name in {"runtime.log", "console.log"} and FATAL_LOG_LINE.search(content):
        return f"{path.name}: uncaught error or crash marker"
    return None


def json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate field {key}")
        data[key] = value
    return data


def is_json_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def read_record(path: Path) -> dict[str, object]:
    try:
        record: object = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=json_object
        )
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not is_json_object(record):
        raise ValueError(f"{path}: expected a JSON object")
    return record


def evidence_problems(bundle: Path, surface: str, revision: str) -> list[str]:
    required = (*COMMON_FILES, *SURFACE_FILES[surface], "health.json")
    problems = [
        problem
        for name in required
        if (problem := artifact_problem(bundle / name)) is not None
    ]
    if problems:
        return problems
    health = read_record(bundle / "health.json")
    if health.get("revision") != revision or health.get("surface") != surface:
        problems.append(
            "health.json: revision or surface does not match the requested review"
        )
    fields = HEALTH_FIELDS
    if surface == "web":
        fields = (*fields, "console_errors", "network_errors")
    for field in fields:
        value: object = health.get(field)
        if type(value) is not int or value != 0:
            problems.append(
                f"health.json: {field} must be integer zero (got {value!r})"
            )
    return problems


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
