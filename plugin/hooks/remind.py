"""Suggest the annotated recipe for a simple pytest invocation, without running it."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast
from uuid import UUID

# Attribute lines such as [doc("...")] may sit between the marker and the recipe.
MAPPING = re.compile(r"^# agent-practice-builds: pytest[ \t]*\n(?:[ \t]*\[[^\n]*\][ \t]*\n)*([A-Za-z_][\w-]*)[ \t]+\*\w+[ \t]*:", re.M)


def reminder(command: str, cwd: Path) -> str | None:
    # Keep expansions, pipelines, redirects and shell control flow out of suggestions.
    if any(char in command for char in "\n\r;&|<>()`$*?[]#~\\"):
        return None
    args = shlex.split(command)
    if args[:2] == ["uv", "run"]:
        args = args[2:]
    if args[:1] in (["python3"], ["python"]) and args[1:3] == ["-m", "pytest"]:
        args = args[2:]
    if args[:1] != ["pytest"] or {"--help", "-h", "--version"}.intersection(args):
        return None
    # Recipes run from their justfile directory. Forward relative arguments only there.
    for name in ("justfile", "Justfile", ".justfile"):
        path = cwd / name
        if path.is_file():
            recipes = MAPPING.findall(path.read_text(encoding="utf-8"))
            if len(recipes) == 1:
                return "Use the project's scratch settings with " + shlex.join(["just", recipes[0], *args[1:]])
            break
    return None


def json_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("expected a JSON object")  # the caller answers malformed events with no reply
    return cast("dict[str, object]", value)


def optional_text(value: object) -> str | None:
    if value and not isinstance(value, str):
        raise TypeError("expected a JSON string")
    return value if isinstance(value, str) and value else None


def handle(event: dict[str, object]) -> dict[str, object]:
    agy = "toolCall" in event
    payload = json_object(json_object(event["toolCall"])["args"]) if agy else json_object(event.get("tool_input", event.get("toolInput", {})))
    command = payload.get("CommandLine", payload.get("command", payload.get("cmd")))
    response: dict[str, object] = {"decision": "allow"} if agy else {}
    if isinstance(command, str):
        base = Path(optional_text(event.get("cwd")) or Path.cwd())
        workdir = optional_text(payload.get("Cwd")) or optional_text(payload.get("workdir")) or optional_text(payload.get("cwd")) or "."
        message = reminder(command, base / workdir)
        if message and agy:
            response["reason"] = message
        elif message:
            response["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "additionalContext": message}
    return response


def agy_pending(event: dict[str, object]) -> Path:
    conversation = str(UUID(str(event["conversationId"])))  # a non-string id fails to parse
    directory = Path(os.environ.get("PLUGIN_DATA") or Path.home() / ".cache/agent-practice-builds")
    return directory / (conversation + ".reminder")


def agy_queue(path: Path, message: str) -> None:
    # PreToolUse allow reasons stay in the host. Deliver advice on its next model call.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as pending:
        pending.write(message)
    Path(pending.name).replace(path)


def dispatch(event: dict[str, object], deliver: bool) -> dict[str, object]:
    if deliver:
        path = agy_pending(event)
        if not path.is_file():
            return {}
        message = path.read_text()
        path.unlink(missing_ok=True)
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    response = handle(event)
    if "toolCall" in event and isinstance(reason := response.get("reason"), str) and reason and event.get("conversationId"):
        agy_queue(agy_pending(event), reason)
    return response


if __name__ == "__main__":
    try:
        result = dispatch(json_object(json.load(sys.stdin)), sys.argv[1:] == ["--deliver"])
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        result = {}
    if result:
        print(json.dumps(result))
