"""Pure parsing helpers for the feature drift checker."""

from __future__ import annotations

import re
from pathlib import Path

_FLAG = r"(?<![\w-])(?:--[A-Za-z0-9][A-Za-z0-9_-]*|-[A-Za-z])(?![\w-])"
_FLAGS = re.compile(_FLAG)
_RECIPE = re.compile(r"(?<![\w.-])just[ \t]+([A-Za-z_][A-Za-z0-9_-]*)")
_TOKEN = re.compile(_FLAG + r"|(?:\.?\.?/)?(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_USAGE = re.compile(r"usage:", re.IGNORECASE)
_COMMANDS_HEADING = re.compile(r"^(?:commands|subcommands)\s*:?\s*$", re.IGNORECASE)
_COMMAND_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_-]*)(?:\s{2,}|\s*$)")


def parse_flags(text: str) -> set[str]:
    return set(_FLAGS.findall(text))


def subcommands_from_usage(text: str) -> set[str]:
    found: set[str] = set()
    for line in text.splitlines():
        if not _USAGE.search(line):
            continue
        visible = re.sub(r"\[[^\[\]]*\]", " ", line)
        for group in re.findall(r"\{([^{}]+)\}", visible):
            parts = [part.strip() for part in group.split(",")]
            if parts and all(_IDENT.fullmatch(part) for part in parts):
                found.update(parts)
    return found


def subcommands_from_section(text: str) -> set[str]:
    found: set[str] = set()
    in_section = False
    entry_indent: int | None = None
    for line in text.splitlines():
        if _COMMANDS_HEADING.fullmatch(line.strip()):
            in_section, entry_indent = True, None
        elif in_section and not line[:1].isspace():
            in_section = False
        elif in_section and line.strip():
            indent = len(line) - len(line.lstrip())
            entry_indent = indent if entry_indent is None else entry_indent
            if indent == entry_indent and (match := _COMMAND_LINE.match(line)):
                found.add(match.group(1))
    return found


def parse_subcommands(text: str) -> set[str]:
    return subcommands_from_usage(text) | subcommands_from_section(text)


def parse_just_list(text: str) -> set[str]:
    return {
        words[0]
        for line in text.splitlines()
        if line[:1].isspace() and (words := line.split()) and _IDENT.fullmatch(words[0])
    }


def claimed_in_docs(docs: str, marker: str, *, python_module: bool) -> tuple[set[str], set[str]]:
    flags: set[str] = set()
    subcommands: set[str] = set()
    for line in docs.splitlines():
        tokens = _TOKEN.findall(line)
        positions = [i for i, token in enumerate(tokens) if Path(token).name == marker]
        if not positions:
            continue
        for i in positions:
            if python_module and i and tokens[i - 1] == "-m":
                tokens[i - 1] = ""
            if i + 1 < len(tokens) and _IDENT.fullmatch(tokens[i + 1]):
                subcommands.add(tokens[i + 1])
        flags.update(token for token in tokens if _FLAGS.fullmatch(token))
    return flags, subcommands


def recipe_names(docs: str) -> set[str]:
    return set(_RECIPE.findall(docs))
