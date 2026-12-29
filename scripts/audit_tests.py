#!/usr/bin/env python3
"""Static test-cleanup pre-check for Python, Bash, TypeScript/JS, and Rust tests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from .smell_audit.files import discover_test_files
    from .smell_audit.python_checks import audit_python
    from .smell_audit.rust_checks import audit_rust
    from .smell_audit.script_checks import audit_bash, audit_ts
    from .smell_audit.source_text import AuditConfig
else:
    from smell_audit.files import discover_test_files
    from smell_audit.python_checks import audit_python
    from smell_audit.rust_checks import audit_rust
    from smell_audit.script_checks import audit_bash, audit_ts
    from smell_audit.source_text import AuditConfig

if TYPE_CHECKING:

    from .smell_audit.source_text import Finding

AUDITOR_BY_LANG = {"python": audit_python, "bash": audit_bash, "ts": audit_ts, "rust": audit_rust}


def format_text(files_scanned: int, findings: list[Finding]) -> str:
    by_kind: dict[str, int] = {}
    lines: list[str] = []
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
        lines.append(f"{item.path}:{item.line} [{item.kind}] ({item.lang}) {item.detail}")
    breakdown = ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items())) if by_kind else "none"
    lines.append(f"Summary: scanned {files_scanned} test file(s), {len(findings)} finding(s) ({breakdown})")
    return "\n".join(lines)


def build_json(files_scanned: int, findings: list[Finding]) -> dict[str, object]:
    by_kind: dict[str, int] = {}
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
    return {"files_scanned": files_scanned, "findings": [{"path": f.path, "line": f.line, "lang": f.lang, "kind": f.kind, "detail": f.detail} for f in findings], "summary": {"total": len(findings), "by_kind": by_kind}}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Static pre-check for monolithic, assertionless, sleep-flaky, and tautological tests.")
    parser.add_argument("paths", nargs="*", help="Files or directories to scan (default: .)")
    parser.add_argument("--sidecar", type=Path, default=None, help="Sidecar build directory")
    parser.add_argument("--max-lines", type=int, default=300, help="Max lines per test file before flagging monolithic-file (default: 300)")
    parser.add_argument("--max-tests", type=int, default=20, help="Max test cases per file before flagging monolithic-file (default: 20)")
    parser.add_argument("--lang", action="append", choices=sorted(AUDITOR_BY_LANG), default=[], help="Restrict scan to language(s)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--exit-zero", action="store_true", help="Exit 0 even when findings are reported")
    return parser


def _resolve_sidecar_targets(raw_paths: list[str], sidecar: Path | None, cwd: Path) -> tuple[list[str], Path]:
    plugin_dir = str(Path(__file__).resolve().parents[1] / "plugin")
    if plugin_dir not in sys.path:
        sys.path.insert(0, plugin_dir)
    from hooks.builds_sidecar import resolve_audit_targets

    return resolve_audit_targets(raw_paths, sidecar, cwd)


def _relative_path(path: Path, cwd: Path) -> str:
    try:
        return path.resolve().relative_to(cwd).as_posix()
    except ValueError:
        return path.as_posix()


def _collect_findings(targets: list[tuple[Path, str]], cwd: Path, config: AuditConfig) -> list[Finding]:
    findings: list[Finding] = []
    for path, lang in targets:
        findings.extend(AUDITOR_BY_LANG[lang](_relative_path(path, cwd), path.read_text(encoding="utf-8", errors="replace"), config))
    findings.sort(key=lambda f: (f.path, f.line, f.kind))
    return findings


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_lines < 1 or args.max_tests < 1:
        print("error: --max-lines and --max-tests must be >= 1", file=sys.stderr)
        return 2
    config = AuditConfig(max_lines=args.max_lines, max_tests=args.max_tests)
    try:
        resolved_paths, display_root = _resolve_sidecar_targets(args.paths, args.sidecar, Path.cwd().resolve())
        targets = discover_test_files(resolved_paths, set(args.lang) if args.lang else None)
    except Exception as exc:
        if isinstance(exc, FileNotFoundError) or type(exc).__name__ == "SidecarError":
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise
    findings = _collect_findings(targets, display_root, config)
    print(json.dumps(build_json(len(targets), findings), indent=2) if args.json else format_text(len(targets), findings))
    return 0 if (args.exit_zero or not findings) else 1


if __name__ == "__main__":
    raise SystemExit(main())
