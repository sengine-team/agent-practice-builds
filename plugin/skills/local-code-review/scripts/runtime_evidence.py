"""Check a captured journey bundle: its files, its logs and its health record."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TypeGuard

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
