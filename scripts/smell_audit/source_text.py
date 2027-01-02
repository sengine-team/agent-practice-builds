"""Shared findings model and comment, string and brace handling for the language checks."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    lang: str
    kind: str
    detail: str


@dataclass(frozen=True)
class AuditConfig:
    max_lines: int = 300
    max_tests: int = 20
    profile: str = "gate"
    include_helpers: bool = False


def normalize_expr(text: str) -> str:
    return re.sub(r"\s+", "", text.strip().strip("\"'`"))


C_COMMENT_OR_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/')
BRACE_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'[^\']*\'|`(?:\\.|[^`\\])*`|([{}])')
PAREN_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|\\[()]|([()])')


def _replace_c_token(match: re.Match[str]) -> str:
    token = match.group(0)
    return "" if token.startswith("//") else (re.sub(r"[^\n]", " ", token) if token.startswith("/*") else token)


def strip_c_comments(text: str) -> list[str]:
    return C_COMMENT_OR_STRING_RE.sub(_replace_c_token, text).splitlines()


def strip_bash_comment(line: str) -> str:
    quote, idx = "", 0
    while idx < len(line):
        ch = line[idx]
        if quote:
            if ch == "\\" and quote == '"' and idx + 1 < len(line):
                idx += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1].isspace() or line[idx - 1] in ";(&|"):
            return line[:idx]
        idx += 1
    return line


_DELIM_RE = {"{}": BRACE_TOKEN_RE, "()": PAREN_TOKEN_RE}


def _scan_delims(line: str, delims: str, state: tuple[int, bool], start_col: int = 0) -> tuple[int, bool, int | None]:
    depth, started = state
    for match in _DELIM_RE[delims].finditer(line, start_col):
        if match.group(1) == delims[0]:
            depth, started = depth + 1, True
        elif match.group(1) == delims[1] and started:
            depth -= 1
            if depth == 0:
                return 0, True, match.end()
    return depth, started, None


def extract_delim_block(lines: list[str], start_idx: int, delims: str = "{}", start_col: int = 0) -> tuple[list[str], int, int]:
    depth, started, idx, col = 0, False, start_idx, start_col
    collected: list[str] = []
    while idx < len(lines):
        depth, started, end_col = _scan_delims(lines[idx], delims, (depth, started), col)
        collected.append(lines[idx][col:end_col] if end_col is not None else lines[idx][col:])
        if end_col is not None or (not started and idx > start_idx + 3):
            return collected, idx, end_col if end_col is not None else len(lines[idx])
        idx, col = idx + 1, 0
    return collected, min(idx, len(lines) - 1), len(lines[-1]) if lines else 0


def extract_braced_block(lines: list[str], start_idx: int) -> tuple[list[str], int]:
    return extract_delim_block(lines, start_idx)[:2]


def self_eq_findings(rel_path: str, line_no: int, lang: str, line: str, regexes: tuple[re.Pattern[str], ...]) -> list[Finding]:
    return [Finding(rel_path, line_no, lang, "tautological-assertion", f"self-equality ({m.group(1).strip()})") for regex in regexes for m in regex.finditer(line) if "(" not in m.group(1) and normalize_expr(m.group(1)) == normalize_expr(m.group(2))]
