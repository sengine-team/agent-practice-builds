#!/usr/bin/env python3
"""Diff- and test-scoped comment-slop pre-filter for kill-comments and route-task."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from .comment_audit.classify import audit_file
    from .comment_audit.extract import AuditError
    from .comment_audit.targets import (
        detect_lang,
        discover_diff_files,
        discover_path_files,
        is_test_path,
    )
else:
    from comment_audit.classify import audit_file
    from comment_audit.extract import AuditError
    from comment_audit.targets import (
        detect_lang,
        discover_diff_files,
        discover_path_files,
        is_test_path,
    )

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from .comment_audit.classify import CommentFinding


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
