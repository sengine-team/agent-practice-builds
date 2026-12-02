"""Suggest the annotated recipe for a simple pytest invocation, without running it."""

import json
import os
import re
import shlex
import sys
from tempfile import NamedTemporaryFile
from uuid import UUID
from pathlib import Path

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


def handle(event: dict) -> dict:
    agy = "toolCall" in event
    payload = event["toolCall"]["args"] if agy else event.get("tool_input", event.get("toolInput", {}))
    command = payload.get("CommandLine", payload.get("command", payload.get("cmd")))
    response = {"decision": "allow"} if agy else {}
    if isinstance(command, str):
        base = Path(event.get("cwd") or Path.cwd())
        workdir = payload.get("Cwd") or payload.get("workdir") or payload.get("cwd") or "."
        message = reminder(command, base / workdir)
        if message and agy:
            response["reason"] = message
        elif message:
            response["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "additionalContext": message}
    return response


def agy_pending(event: dict) -> Path:
    conversation = str(UUID(event["conversationId"]))
    directory = Path(os.environ.get("PLUGIN_DATA") or Path.home() / ".cache/agent-practice-builds")
    return directory / (conversation + ".reminder")


def agy_queue(path: Path, message: str) -> None:
    # PreToolUse allow reasons stay in the host. Deliver advice on its next model call.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as pending:
        pending.write(message)
    os.replace(pending.name, path)


def dispatch(event: dict, deliver: bool) -> dict:
    if deliver:
        path = agy_pending(event)
        if not path.is_file():
            return {}
        message = path.read_text()
        path.unlink(missing_ok=True)
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    response = handle(event)
    if "toolCall" in event and response.get("reason") and event.get("conversationId"):
        agy_queue(agy_pending(event), response["reason"])
    return response


if __name__ == "__main__":
    try:
        result = dispatch(json.load(sys.stdin), sys.argv[1:] == ["--deliver"])
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        result = {}
    if result:
        print(json.dumps(result))
