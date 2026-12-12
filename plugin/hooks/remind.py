from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast
from uuid import UUID

MAPPING = re.compile(r"^# agent-practice-builds: pytest[ \t]*\n(?:[ \t]*\[[^\n]*\][ \t]*\n)*([A-Za-z_][\w-]*)[ \t]+\*\w+[ \t]*:", re.M)
GATE = re.compile(r"(?m)^(test|ci|check)(?:[ \t][^:\n]*)?:")
SHELL, COMPOUND, HELP = "\n\r;&|<>()`$*?[]#~\\", "\n\r;&|<>()`", {"-h", "--help", "--version"}


def exe(token: str) -> str:
    return Path(token).name.removesuffix(".exe")


def just_text(cwd: Path, walk: bool = False) -> str | None:
    path = next((folder / name for folder in ((cwd, *cwd.parents) if walk else (cwd,)) for name in ("justfile", "Justfile", ".justfile") if (folder / name).is_file()), None)
    return None if path is None else path.read_text(encoding="utf-8")


def strip_runner(args: list[str]) -> list[str]:
    launched = False
    while args:
        name = exe(args[0])
        if name == "uv" and args[1:2] == ["run"]:
            args, launched = args[2:], True
        elif name in {"npx", "pnpm", "npm"} and len(args) > 1 and exe(args[1]) in {"vitest", "pytest", "ctest", "shellspec"}:
            args, launched = args[1:], True
        elif name.startswith("python") and args[1:3] == ["-m", "pytest"]:
            args = args[2:]
        elif launched and args[0][:1] == "-":
            args = args[1:]
        else:
            break
    return args


def reminder(command: str, cwd: Path) -> str | None:
    args = [] if any(char in command for char in SHELL) else strip_runner(shlex.split(command))
    recipes = MAPPING.findall(just_text(cwd) or "")
    return None if args[:1] != ["pytest"] or HELP.intersection(args) or len(recipes) != 1 else "Use the project's scratch settings with " + shlex.join(["just", recipes[0], *args[1:]])


def tokens(command: str) -> list[str]:
    args = shlex.split(command)
    return args[next((i for i, item in enumerate(args) if not ("=" in item and item.split("=", 1)[0].isidentifier())), len(args)) :]


def is_raw(tool: str, tail: list[str]) -> bool:
    return tool in {"pytest", "vitest", "ctest", "shellspec"} or (tool == "cargo" and bool(tail[:1] and tail[0] in {"test", "build", "clippy"})) or (tool in {"npm", "pnpm"} and (tail[:1] == ["test"] or tail[:2] == ["run", "test"])) or (tool == "go" and tail[:1] == ["test"])


def raw_tool(args: list[str]) -> tuple[str, list[str]] | None:
    rest = strip_runner(args)
    tool, tail = (exe(rest[0]), rest[1:]) if rest else ("", [])
    return (tool, tail) if is_raw(tool, tail) else None


def targeted(tool: str, tail: list[str]) -> bool:
    rest = tail[1:] if tool in {"cargo", "go"} or tail[:1] == ["test"] else tail[2:] if tail[:2] == ["run", "test"] else tail
    return any(not item.startswith("-") and item.rstrip("/") not in {".", "./", "./...", "tests", "./tests", "test", "run"} and ((tool in {"cargo", "go"} and (prev in {"-run", "-bench", "-list", "-skip", "--test", "--bin", "--example", "--bench", "--package", "-p"} or ("/" in item and not prev.startswith("-")))) or (tool not in {"cargo", "go"} and ("/" in item or "\\" in item or "::" in item or item.endswith((".py", ".js", ".ts", ".tsx", ".go", ".rs"))))) for prev, item in zip(["", *rest], rest, strict=False))


def guard(command: str, cwd: Path) -> str | None:
    args = [] if os.environ.get("AGENT_PRACTICE_BUILDS_ALLOW_RAW_TEST") == "1" or any(char in command for char in COMPOUND) else tokens(command)
    found, text = None if not args or exe(args[0]) in {"wait-for-cpu", "just"} or HELP.intersection(args) else raw_tool(args), just_text(cwd, True)
    return None if found is None else "Run just test or just ci; prefix a targeted run with wait-for-cpu." if text is not None and GATE.search(text) else "Prefix this suite with wait-for-cpu." if text is None and shutil.which("wait-for-cpu") and not targeted(*found) else None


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
        cwd = Path(optional_text(event.get("cwd")) or Path.cwd()) / (optional_text(payload.get("Cwd")) or optional_text(payload.get("workdir")) or optional_text(payload.get("cwd")) or ".")
        if blocked := guard(command, cwd):
            return {"decision": "deny", "reason": blocked} if agy else {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": blocked}}
        if message := reminder(command, cwd):
            response["reason" if agy else "hookSpecificOutput"] = message if agy else {"hookEventName": "PreToolUse", "additionalContext": message}
    return response


def agy_pending(event: dict[str, object]) -> Path:
    return Path(os.environ.get("PLUGIN_DATA") or Path.home() / ".cache/agent-practice-builds") / (str(UUID(str(event["conversationId"]))) + ".reminder")  # a non-string id fails to parse


def agy_queue(path: Path, message: str) -> None:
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
