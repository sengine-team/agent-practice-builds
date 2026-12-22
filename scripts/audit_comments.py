#!/usr/bin/env python3
"""Diff- and test-scoped comment-slop pre-filter for kill-comments and route-task."""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import tokenize
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

SKIP_DIRS = frozenset({
    "__pycache__", ".git", ".hg", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".tox", ".venv", ".worktrees", "build", "dist", "mutants", "node_modules", "target", "venv",
})
LANG_BY_SUFFIX: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".sh": "shell",
    ".bash": "shell",
    ".bats": "shell",
    ".zsh": "shell",
    ".ts": "cfamily",
    ".tsx": "cfamily",
    ".js": "cfamily",
    ".jsx": "cfamily",
    ".mjs": "cfamily",
    ".cjs": "cfamily",
    ".rs": "cfamily",
    ".go": "cfamily",
    ".c": "cfamily",
    ".cc": "cfamily",
    ".cpp": "cfamily",
    ".h": "cfamily",
    ".hpp": "cfamily",
    ".qml": "cfamily",
    ".lua": "lua",
}
TEST_SUFFIXES = (".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx", ".test.js", ".spec.js", ".bats")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
C_TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|///[^\n]*|//![^\n]*|//[^\n]*|/\*\*[\s\S]*?\*/|/\*[\s\S]*?\*/',
)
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


class AuditError(Exception):
    """Raised when git diff or input paths cannot be read."""


@dataclass(frozen=True)
class CommentEntry:
    line: int
    raw: str
    body: str
    inline: bool


@dataclass(frozen=True)
class CommentFinding:
    path: str
    line: int
    lang: str
    kind: str
    text: str
    detail: str


def is_test_path(path: Path) -> bool:
    name = path.name
    if any(name.endswith(suffix) for suffix in TEST_SUFFIXES):
        return True
    if name.startswith("test_") or path.stem.endswith("_test"):
        return True
    return any(part in {"tests", "test", "__tests__"} for part in path.parts[:-1])


def detect_lang(path: Path) -> str | None:
    return LANG_BY_SUFFIX.get(path.suffix.lower())


def _run_git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    argv = ["git", "-c", "core.quotepath=off", *args]
    try:
        return subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise AuditError(f"git failed ({' '.join(args[:2])}): {exc}") from exc


def parse_diff_changed_lines(diff_text: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ "):
            target = raw_line[4:].split("\t", 1)[0].strip()
            if target == "/dev/null":
                current_file = None
            else:
                current_file = target
                changed.setdefault(current_file, set())
            continue
        if current_file is None:
            continue
        match = HUNK_RE.match(raw_line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count > 0:
            changed[current_file].update(range(start, start + count))
    return changed


def _diff_against_repo(repo: Path, base: str | None, *, committed_only: bool) -> str:
    base_diff_args = ["diff", "--no-ext-diff", "--no-prefix", "-U0", "--diff-filter=ACMR"]
    if base:
        mb = _run_git(repo, ["merge-base", base, "HEAD"])
        if mb.returncode != 0:
            raise AuditError(f"cannot compute merge-base for {base!r}: {mb.stderr.strip()}")
        merge_base = mb.stdout.strip()
        diff_range = [f"{merge_base}...HEAD"] if committed_only else [merge_base]
        diff = _run_git(repo, [*base_diff_args, *diff_range])
    else:
        diff = _run_git(repo, [*base_diff_args, "HEAD"])
        if diff.returncode != 0:
            diff = _run_git(repo, [*base_diff_args, "--cached"])
    if diff.returncode != 0:
        raise AuditError(f"git diff failed: {diff.stderr.strip()}")
    return diff.stdout


def _collect_untracked(repo: Path, existing: dict[Path, set[int] | None]) -> None:
    untracked = _run_git(repo, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode != 0:
        raise AuditError(f"git ls-files failed: {untracked.stderr.strip()}")
    for rel in untracked.stdout.splitlines():
        full = (repo / rel.strip()).resolve()
        if full.is_file() and full not in existing:
            existing[full] = None


def discover_diff_files(
    repo: Path,
    base: str | None,
    *,
    committed_only: bool,
    include_untracked: bool,
) -> dict[Path, set[int] | None]:
    diff_stdout = _diff_against_repo(repo, base, committed_only=committed_only)
    result: dict[Path, set[int] | None] = {}
    for rel, lines in parse_diff_changed_lines(diff_stdout).items():
        full = (repo / rel).resolve()
        if full.is_file():
            result[full] = lines
    if include_untracked:
        _collect_untracked(repo, result)
    return result


def _walk_directory(root: Path, found: dict[Path, set[int] | None]) -> None:
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            if child.is_dir() and child.name not in SKIP_DIRS:
                stack.append(child)
            elif child.is_file():
                found[child.resolve()] = None


def discover_path_files(targets: list[str]) -> dict[Path, set[int] | None]:
    found: dict[Path, set[int] | None] = {}
    for raw in targets:
        path = Path(raw)
        if not path.exists():
            raise AuditError(f"path not found: {raw}")
        if path.is_file():
            found[path.resolve()] = None
        else:
            _walk_directory(path, found)
    return found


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
    quote = ""
    idx = 0
    limit = len(line)
    while idx < limit:
        ch = line[idx]
        if quote:
            step = 2 if (ch == "\\" and quote == '"' and idx + 1 < limit) else 1
            if step == 1 and ch == quote:
                quote = ""
            idx += step
            continue
        if ch in "'\"":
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


def _relative_display(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def collect_findings(
    targets: Mapping[Path, set[int] | None],
    root: Path,
    *,
    changed_lines_only: bool,
    tests_only: bool,
) -> tuple[int, list[CommentFinding]]:
    scanned = 0
    findings: list[CommentFinding] = []
    for path in sorted(targets, key=lambda p: p.as_posix()):
        lang = detect_lang(path)
        if lang is None:
            continue
        rel = _relative_display(path, root)
        if tests_only and not is_test_path(Path(rel)):
            continue
        scanned += 1
        allowed = targets[path] if changed_lines_only else None
        text = path.read_text(encoding="utf-8", errors="replace")
        findings.extend(audit_file(rel, text, lang, allowed))
    findings.sort(key=lambda item: (item.path, item.line, item.kind))
    return scanned, findings


def format_text(files_scanned: int, findings: Iterable[CommentFinding]) -> str:
    items = list(findings)
    counts = Counter(item.kind for item in items)
    rendered = [f"{item.path}:{item.line} [{item.kind}] ({item.lang}) {item.text}" for item in items]
    breakdown = ", ".join(f"{kind}={counts[kind]}" for kind in sorted(counts)) or "none"
    rendered.append(f"Summary: scanned {files_scanned} file(s), {len(items)} finding(s) ({breakdown})")
    return "\n".join(rendered)


def build_json(files_scanned: int, findings: list[CommentFinding]) -> dict[str, object]:
    counts = dict(sorted(Counter(item.kind for item in findings).items()))
    records = [
        {
            "path": item.path,
            "line": item.line,
            "lang": item.lang,
            "kind": item.kind,
            "text": item.text,
            "detail": item.detail,
        }
        for item in findings
    ]
    return {"files_scanned": files_scanned, "findings": records, "summary": {"total": len(findings), "by_kind": counts}}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Diff- and test-scoped pre-filter for narrating, changelog, hedging, restating, and commented-out-code slop.",
    )
    parser.add_argument("paths", nargs="*", help="Explicit files or directories to scan (defaults to git diff when omitted)")
    parser.add_argument("--repo", type=Path, default=Path(), help="Repository root for git diff discovery (default: .)")
    parser.add_argument("--diff", action="store_true", help="Scan files touched in git diff even when paths are not given")
    parser.add_argument("--base", help="Git base ref to diff against (uses merge-base with HEAD)")
    parser.add_argument("--committed-only", action="store_true", help="With --base, diff merge-base...HEAD instead of working tree")
    parser.add_argument("--include-untracked", action="store_true", help="Include untracked files during git diff discovery")
    parser.add_argument("--changed-lines", action="store_true", help="In diff mode, flag only added or modified hunk lines")
    parser.add_argument("--tests-only", action="store_true", help="Restrict scanning to test files")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    parser.add_argument("--exit-zero", action="store_true", help="Exit 0 even when findings are reported")
    return parser


def _resolve_targets(args: argparse.Namespace, repo: Path, use_diff: bool) -> dict[Path, set[int] | None]:
    if not use_diff:
        return discover_path_files(args.paths)
    targets = discover_diff_files(
        repo,
        args.base,
        committed_only=bool(args.committed_only),
        include_untracked=bool(args.include_untracked),
    )
    if not args.paths:
        return targets
    explicit = {Path(raw).resolve() for raw in args.paths}
    return {
        path: lines
        for path, lines in targets.items()
        if path in explicit or any(parent in explicit for parent in path.parents)
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = args.repo.resolve()
    use_diff = bool(args.diff or args.base or not args.paths)
    try:
        targets = _resolve_targets(args, repo, use_diff)
    except AuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    root = repo if use_diff else Path.cwd().resolve()
    scanned, findings = collect_findings(
        targets,
        root,
        changed_lines_only=bool(use_diff and args.changed_lines),
        tests_only=bool(args.tests_only),
    )
    output = json.dumps(build_json(scanned, findings), indent=2) if args.json else format_text(scanned, findings)
    print(output)
    return 0 if (args.exit_zero or not findings) else 1


if __name__ == "__main__":
    raise SystemExit(main())
