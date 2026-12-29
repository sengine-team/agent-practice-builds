"""Find the comments in Python, shell, Lua and C-family source text."""

from __future__ import annotations

import io
import re
import tokenize
from dataclasses import dataclass

C_TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|///[^\n]*|//![^\n]*|//[^\n]*|/\*\*[\s\S]*?\*/|/\*[\s\S]*?\*/',
)


class AuditError(Exception):
    """Raised when git diff or input paths cannot be read."""


@dataclass(frozen=True)
class CommentEntry:
    line: int
    raw: str
    body: str
    inline: bool


def extract_python_comments(text: str) -> list[CommentEntry]:
    lines = text.splitlines()
    entries: list[CommentEntry] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            lineno, col = tok.start
            raw = tok.string
            prefix_code = lines[lineno - 1][:col].strip() if 1 <= lineno <= len(lines) else ""
            entries.append(CommentEntry(lineno, raw, raw.lstrip("#").strip(), bool(prefix_code)))
    except (tokenize.TokenError, IndentationError):
        return entries
    return entries


def _is_boundary(line: str, idx: int) -> bool:
    return idx == 0 or line[idx - 1].isspace() or line[idx - 1] in ";(&|"


def _find_line_comment(line: str, marker: str, *, require_boundary: bool) -> int | None:
    """Return where marker starts a comment outside quotes, or None."""
    quote = ""
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if quote:
            if ch == "\\" and quote == '"' and idx + 1 < len(line):
                idx += 1  # the escaped character cannot close the quote
            elif ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif line.startswith(marker, idx) and (not require_boundary or _is_boundary(line, idx)):
            return idx
        idx += 1
    return None


def extract_line_marker_comments(text: str, marker: str, *, require_boundary: bool) -> list[CommentEntry]:
    entries: list[CommentEntry] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        idx = _find_line_comment(line, marker, require_boundary=require_boundary)
        if idx is None:
            continue
        raw = line[idx:]
        body = raw[len(marker):].lstrip(marker[0]).strip()
        entries.append(CommentEntry(lineno, raw, body, bool(line[:idx].strip())))
    return entries


def _expand_block_comment(token: str, lineno: int, inline: bool, lines: list[str]) -> list[CommentEntry]:
    result: list[CommentEntry] = []
    for offset, subline in enumerate(token[2:-2].splitlines()):
        cleaned = subline.strip().lstrip("*").strip()
        if not cleaned:
            continue
        cur_line = lineno + offset
        raw_line = lines[cur_line - 1].strip() if 1 <= cur_line <= len(lines) else cleaned
        result.append(CommentEntry(cur_line, raw_line, cleaned, inline if offset == 0 else False))
    return result


def extract_cfamily_comments(text: str) -> list[CommentEntry]:
    entries: list[CommentEntry] = []
    lines = text.splitlines()
    for match in C_TOKEN_RE.finditer(text):
        token = match.group(0)
        if token.startswith(("///", "//!", "/**")) or not token.startswith(("//", "/*")):
            continue
        start = match.start()
        lineno = text.count("\n", 0, start) + 1
        inline = bool(text[text.rfind("\n", 0, start) + 1 : start].strip())
        if token.startswith("//"):
            entries.append(CommentEntry(lineno, token, token[2:].strip(), inline))
        else:
            entries.extend(_expand_block_comment(token, lineno, inline, lines))
    return entries


def extract_comments(text: str, lang: str) -> list[CommentEntry]:
    if lang == "python":
        return extract_python_comments(text)
    if lang == "shell":
        return extract_line_marker_comments(text, "#", require_boundary=True)
    if lang == "lua":
        return extract_line_marker_comments(text, "--", require_boundary=False)
    return extract_cfamily_comments(text)
