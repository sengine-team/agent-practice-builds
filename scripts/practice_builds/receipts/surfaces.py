"""Find the live surfaces a repository declares and the paths that belong to them."""

from __future__ import annotations

import re
from pathlib import Path

from .store import git

BUILTIN_GLOBS = ("systemd/user/*.service", "systemd/user/*.timer", "install.sh")


def glob_regex(pattern: str) -> re.Pattern[str]:
    out = ""
    for part in re.split(r"(\*\*/?|\*|\?)", pattern):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
    return re.compile(out + r"\Z")


def matches(path: str, globs: list[str]) -> bool:
    return any(glob_regex(g).match(path) for g in globs)


def field_value(raw: str) -> str | list[str]:
    """Read a [list], a plain value, or an empty value whose `- item` lines follow."""
    if raw.startswith("[") and raw.endswith("]"):
        return [v.strip().strip("'\"") for v in raw[1:-1].split(",") if v.strip()]
    return raw.strip("'\"") if raw else []


def parse_frontmatter(text: str) -> dict[str, str | list[str]]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    data: dict[str, str | list[str]] = {}
    key = ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        item, current = re.match(r"\s+-\s+(.*)", line), data.get(key)
        if item and isinstance(current, list):
            current.append(item.group(1).strip().strip("'\""))
        elif pair := re.match(r"([A-Za-z_][\w-]*):\s*(.*)", line):
            key = pair.group(1)
            data[key] = field_value(pair.group(2).strip())
    return data


def tracked(repo: Path, sha: str) -> list[str]:
    return git(repo, "ls-tree", "-r", "-z", "--name-only", sha).stdout.split("\0")[:-1]


def builtin_globs(files: list[str]) -> list[str]:
    return [*BUILTIN_GLOBS, *(["plugin/**"] if "plugin/manifest.json" in files else [])]


def feature_surfaces(repo: Path, sha: str, files: list[str]) -> dict[str, tuple[str, list[str]]]:
    found: dict[str, tuple[str, list[str]]] = {}
    for name in files:
        if re.fullmatch(r"docs/features/[^/]+\.md", name):
            meta = parse_frontmatter(git(repo, "show", f"{sha}:{name}").stdout)
            kind, globs = meta.get("install_kind"), meta.get("source_paths")
            if isinstance(kind, str) and kind and isinstance(globs, list) and globs:
                found[Path(name).stem] = (kind, globs)
    return found
