from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast
from uuid import UUID

if __package__:
    from .guidance import guard, reminder
else:
    # Hosts run this file with python3 -I, which leaves its own folder off the import path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from hooks.guidance import guard, reminder


def json_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("expected a JSON object")  # the caller answers malformed events with no reply
    return cast("dict[str, object]", value)


def optional_text(value: object) -> str | None:
    if value and not isinstance(value, str):
        raise TypeError("expected a JSON string")
    return value if isinstance(value, str) and value else None


def command_folder(event: dict[str, object], payload: dict[str, object]) -> Path:
    base = Path(optional_text(event.get("cwd")) or Path.cwd())
    return base / next((folder for key in ("Cwd", "workdir", "cwd") if (folder := optional_text(payload.get(key)))), ".")


def refusal(reason: str, agy: bool) -> dict[str, object]:
    if agy:
        return {"decision": "deny", "reason": reason}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def advice(message: str | None, agy: bool) -> dict[str, object]:
    """Let the command run, with the reminder when there is one."""
    if agy:
        return {"decision": "allow", "reason": message} if message else {"decision": "allow"}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}} if message else {}


def handle(event: dict[str, object]) -> dict[str, object]:
    agy = "toolCall" in event
    payload = json_object(json_object(event["toolCall"])["args"]) if agy else json_object(event.get("tool_input", event.get("toolInput", {})))
    command = payload.get("CommandLine", payload.get("command", payload.get("cmd")))
    if not isinstance(command, str):
        return advice(None, agy)
    cwd = command_folder(event, payload)
    if blocked := guard(command, cwd):
        return refusal(blocked, agy)
    return advice(reminder(command, cwd), agy)


def agy_pending(event: dict[str, object]) -> Path:
    return Path(os.environ.get("PLUGIN_DATA") or Path.home() / ".cache/agent-practice-builds") / (str(UUID(str(event["conversationId"]))) + ".reminder")  # a non-string id fails to parse


def agy_queue(path: Path, message: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as pending:
        pending.write(message)
    Path(pending.name).replace(path)


def dispatch(event: dict[str, object], deliver: bool) -> dict[str, object]:
    if deliver:
        if not (path := agy_pending(event)).is_file():
            return {}
        message = path.read_text()
        path.unlink(missing_ok=True)
        return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}
    response = handle(event)
    if "toolCall" in event and response.get("decision") == "allow" and isinstance(reason := response.get("reason"), str) and reason and event.get("conversationId"):
        agy_queue(agy_pending(event), reason)
    return response


if __name__ == "__main__":
    try:
        result = dispatch(json_object(json.load(sys.stdin)), sys.argv[1:] == ["--deliver"])
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        result = {}
    if result:
        print(json.dumps(result))
