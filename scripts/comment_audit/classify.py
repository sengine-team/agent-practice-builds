"""Decide which comments add nothing and why."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .extract import extract_comments

if TYPE_CHECKING:

    from .extract import CommentEntry

ENCODING_RE = re.compile(r"coding[:=]\s*[-\w.]+")
DIRECTIVE_RE = re.compile(
    r"\b(?:noqa|type:\s*ignore|pyright:|mypy:|pylint:|fmt:|ruff:|isort:|pragma:|"
    r"shellcheck|eslint|biome-ignore|ts-ignore|ts-expect-error|ts-nocheck|prettier-ignore|"
    r"clippy::|safety:|agent-practice-builds:|agent-practice-docs:|markdownlint|yamllint|"
    r"spdx-license-identifier|copyright|license)\b",
    re.IGNORECASE,
)
WHY_CUE_RE = re.compile(
    r"\b(?:because|workaround|invariant|quirk|rfc\s*\d+|spec|posix|macos|windows|linux|darwin|"
    r"race|lock|deadlock|cannot|prevents?|otherwise|avoid(?:s|ing)?|ensures?|requires?|"
    r"guarantees?|must\s+(?:not|be|stay|remain|run|happen)|upstream|platform|compat(?:ibility)?|"
    r"perf(?:ormance)?|latency|order(?:ing)?|thread[- ]?safe|atomic|idempotent|utf-?8|"
    r"escaping|security|sandbox)\b",
    re.IGNORECASE,
)
BANNER_RE = re.compile(r"^(?:[=\-*#~_]{3,}.*|.+[=\-*#~_]{3,})$")
CHANGELOG_RE = re.compile(
    r"(?:^\d{4}-\d{2}-\d{2}\s*[:\-])|"
    r"(?:\b(?:fixed|fixes|closes|resolves|reverted?|see|per)\s+(?:#\d+|pr\s*#?\d+|issue\s*#?\d+|[A-Z]{2,10}-\d+)\b)|"
    r"(?:\b(?:added|removed|changed|updated|refactored|moved|migrated|introduced|deprecated)\s+(?:for|in|by|from|to\s+support)\b)|"
    r"(?:\b(?:previously|used\s+to|was\s+originally|old\s+implementation|legacy\s+behavior)\b)",
    re.IGNORECASE,
)
HEDGING_RE = re.compile(
    r"\b(?:hack|kludge|xxx|probably\s+fine|should\s+work|hopefully|might\s+need|"
    r"not\s+sure(?:\s+if)?|temp(?:orary)?\s+fix|quick\s+fix|dirty\s+fix|ugly\s+(?:hack|workaround)|for\s+now)\b",
    re.IGNORECASE,
)
CODE_KW_RE = re.compile(
    r"^(?:def\s+\w+\s*\(|async\s+def\s+\w+\s*\(|class\s+\w+[:(\s]|import\s+[\w.]+|"
    r"from\s+[\w.]+\s+import\s+|const\s+\w+\s*=|let\s+(?:mut\s+)?\w+\s*=|var\s+\w+\s*=|"
    r"function\s+\w+\s*\(|export\s+(?:const|let|function|class|default)\b|"
    r"(?:pub\s+)?fn\s+\w+\s*\(|if\s*\([^)]+\)|for\s*\([^)]+\)|while\s*\([^)]+\)|"
    r"if\s+[^:]+:\s*$|for\s+\w+\s+in\s+.+:\s*$|elif\s+.+:\s*$|except\b.*:\s*$|try:\s*$|else:\s*$|"
    r"(?:return|raise|yield)\s+(?:None|True|False|\d+|['\"\[{(]|[\w.]+\s*\(|[^ ]+\s*[+\-*/=<>])|"
    r"[A-Za-z_][\w.\[\]]*\s*(?:\+|-|\*|/)?=\s*(?:['\"\[{(\d-]|[A-Za-z_][\w.]*(?:\(|\[|\s*[+\-*/]|$))|"
    r"[A-Za-z_][\w.]*\s*\([^)]*\)\s*;?$)",
)
NARRATING_RE = re.compile(
    r"^(?:step\s+\d+\s*[:.\-]|(?:validate|check|verify|loop\s+over|iterate(?:\s+over|\s+through)?|"
    r"return|init(?:ialize)?|create|make|build|construct|set|assign|update|modify|parse|load|"
    r"read|write|save|store|fetch|get|retrieve|compute|calculate|increment|decrement|append|"
    r"add|remove|delete|insert|convert|format|transform|render|print|log|emit|call|invoke|run|"
    r"execute|handle|process|sort|filter|map|split|join|strip|clean|reset|close|open|start|stop|"
    r"helper\s+functions?|imports?|constants?|variables?|main\s+logic|end\s+of)\b)",
    re.IGNORECASE,
)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")
CAMEL_SPLIT_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\d|$)|\d+")
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from", "if",
    "in", "into", "is", "it", "its", "of", "on", "or", "that", "the", "this",
    "to", "up", "via", "with",
})


@dataclass(frozen=True)
class CommentFinding:
    path: str
    line: int
    lang: str
    kind: str
    text: str
    detail: str


def _normalize_words(text: str) -> set[str]:
    words: set[str] = set()
    for raw_word in WORD_RE.findall(text):
        for part in CAMEL_SPLIT_RE.findall(raw_word):
            lower = part.lower()
            if len(lower) >= 2 and lower not in STOPWORDS:
                words.add(lower)
    return words


def _adjacent_code_line(lines: list[str], entry: CommentEntry) -> str:
    idx = entry.line - 1
    if entry.inline and 0 <= idx < len(lines):
        line = lines[idx]
        pos = line.find(entry.raw)
        return line[:pos] if pos >= 0 else line
    for nxt in range(idx + 1, min(len(lines), idx + 3)):
        candidate = lines[nxt].strip()
        if candidate and not candidate.startswith(("#", "//", "--", "/*", "*")):
            return candidate
    return ""


def _is_restating(body: str, code_line: str) -> bool:
    if not code_line:
        return False
    comment_words = _normalize_words(body)
    if len(comment_words) < 2:
        return False
    code_words = _normalize_words(code_line)
    if not code_words:
        return False
    overlap = len(comment_words & code_words)
    return (overlap / len(comment_words)) >= 0.65


def _should_keep_directive(entry: CommentEntry) -> bool:
    if not entry.body:
        return True
    if entry.line == 1 and entry.raw.startswith("#!"):
        return True
    if entry.line <= 2 and ENCODING_RE.search(entry.body):
        return True
    return DIRECTIVE_RE.search(entry.raw) is not None


def _classify_unconditional(body: str) -> tuple[str, str] | None:
    rules = (
        (CODE_KW_RE.match(body), "commented-out-code", "comment resembles executable code"),
        (CHANGELOG_RE.search(body), "changelog-comment", "history or ticket reference belongs in git log"),
        (HEDGING_RE.search(body), "hedging-comment", "apology or hedging marker instead of an explicit fix or invariant"),
        (BANNER_RE.match(body), "narrating-comment", "decorative section banner"),
    )
    for matched, kind, detail in rules:
        if matched:
            return kind, detail
    return None


def classify_comment(entry: CommentEntry, lines: list[str]) -> tuple[str, str] | None:
    if _should_keep_directive(entry):
        return None
    direct = _classify_unconditional(entry.body)
    if direct is not None or WHY_CUE_RE.search(entry.body):
        return direct
    if NARRATING_RE.match(entry.body) and len(entry.body.split()) <= 12:
        return "narrating-comment", "step-by-step narration of obvious code"
    if _is_restating(entry.body, _adjacent_code_line(lines, entry)):
        return "restating-comment", "comment restates identifiers already visible in adjacent code"
    return None


def audit_file(
    rel_path: str,
    text: str,
    lang: str,
    allowed_lines: set[int] | None,
) -> list[CommentFinding]:
    lines = text.splitlines()
    findings: list[CommentFinding] = []
    for entry in extract_comments(text, lang):
        if allowed_lines is not None and entry.line not in allowed_lines:
            continue
        verdict = classify_comment(entry, lines)
        if verdict is None:
            continue
        kind, detail = verdict
        snippet = entry.raw if len(entry.raw) <= 90 else f"{entry.raw[:87]}..."
        findings.append(CommentFinding(rel_path, entry.line, lang, kind, snippet, detail))
    return findings
