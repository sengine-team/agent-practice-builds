#!/usr/bin/env python3
"""Static test-cleanup and audit scanner for Python, Bash, TypeScript/JS, and Rust tests."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from .smell_audit.files import discover_test_files, is_helper_file
    from .smell_audit.python_checks import audit_python
    from .smell_audit.quality_checks import (
        FileMetrics,
        audit_non_python_quality,
        audit_python_quality,
    )
    from .smell_audit.rust_checks import audit_rust
    from .smell_audit.script_checks import audit_bash, audit_ts
    from .smell_audit.source_text import AuditConfig
    from .smell_audit.speed_checks import audit_non_python_speed, audit_python_speed
else:
    from smell_audit.files import discover_test_files, is_helper_file
    from smell_audit.python_checks import audit_python
    from smell_audit.quality_checks import (
        FileMetrics,
        audit_non_python_quality,
        audit_python_quality,
    )
    from smell_audit.rust_checks import audit_rust
    from smell_audit.script_checks import audit_bash, audit_ts
    from smell_audit.source_text import AuditConfig
    from smell_audit.speed_checks import audit_non_python_speed, audit_python_speed

if TYPE_CHECKING:
    from .smell_audit.source_text import Finding

AUDITOR_BY_LANG = {"python": audit_python, "bash": audit_bash, "ts": audit_ts, "rust": audit_rust}


def format_text(files_scanned: int, findings: list[Finding], metrics: list[FileMetrics] | None = None) -> str:
    by_kind: dict[str, int] = {}
    lines: list[str] = []
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
        lines.append(f"{item.path}:{item.line} [{item.kind}] ({item.lang}) {item.detail}")
    breakdown = ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items())) if by_kind else "none"
    lines.append(f"Summary: scanned {files_scanned} test file(s), {len(findings)} finding(s) ({breakdown})")
    if metrics is not None:
        loc = sum(m.loc for m in metrics)
        tests = sum(m.test_count for m in metrics)
        mocks = sum(m.mock_count for m in metrics)
        subprocs = sum(m.subprocess_count for m in metrics)
        lines.append(f"Metrics: loc={loc}, tests={tests}, mocks={mocks}, subprocesses={subprocs}")
    return "\n".join(lines)


def build_json(files_scanned: int, findings: list[Finding], metrics: list[FileMetrics] | None = None) -> dict[str, object]:
    by_kind: dict[str, int] = {}
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
    payload: dict[str, object] = {
        "files_scanned": files_scanned,
        "findings": [{"path": f.path, "line": f.line, "lang": f.lang, "kind": f.kind, "detail": f.detail} for f in findings],
        "summary": {"total": len(findings), "by_kind": by_kind},
    }
    if metrics is not None:
        payload["metrics"] = {
            "files": [dataclasses.asdict(m) for m in metrics],
            "totals": {
                "loc": sum(m.loc for m in metrics),
                "test_count": sum(m.test_count for m in metrics),
                "assertion_count": sum(m.assertion_count for m in metrics),
                "mock_count": sum(m.mock_count for m in metrics),
                "subprocess_count": sum(m.subprocess_count for m in metrics),
                "sleep_count": sum(m.sleep_count for m in metrics),
                "error_checks": sum(m.error_checks for m in metrics),
            },
        }
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Static test-cleanup and audit scanner for test suites.")
    parser.add_argument("paths", nargs="*", help="Files or directories to scan (default: .)")
    parser.add_argument("--sidecar", type=Path, default=None, help="Sidecar build directory")
    parser.add_argument("--profile", choices=("gate", "audit"), default="gate", help="Rule profile: gate (default, CI-safe) or audit (adds usefulness and speed-hazard checks)")
    parser.add_argument("--metrics", action="store_true", help="Include per-file and aggregate test metrics in output")
    parser.add_argument("--include-helpers", action="store_true", help="Also scan conftest.py and *_fixture.py helper modules under tests")
    parser.add_argument("--max-lines", type=int, default=300, help="Max lines per test file before flagging monolithic-file (default: 300)")
    parser.add_argument("--max-tests", type=int, default=20, help="Max test cases per file before flagging monolithic-file (default: 20)")
    parser.add_argument("--lang", action="append", choices=sorted(AUDITOR_BY_LANG), default=[], help="Restrict scan to language(s)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--exit-zero", action="store_true", help="Exit 0 even when findings are reported")
    return parser


def _resolve_sidecar_targets(raw_paths: list[str], sidecar: Path | None, cwd: Path) -> tuple[list[str], Path]:
    here = Path(__file__).resolve()
    plugin = next((c for c in (here.parents[1] / "plugin", here.parent / "practice_builds_plugin") if (c / "hooks/builds_sidecar.py").is_file()), None)
    if plugin is None:
        if sidecar is not None:
            raise FileNotFoundError(f"Sidecar helper module unavailable for --sidecar {sidecar}")
        return list(raw_paths), cwd
    sys.path.insert(0, str(plugin)) if str(plugin) not in sys.path else None
    from hooks.builds_sidecar import resolve_audit_targets
    return resolve_audit_targets(raw_paths, sidecar, cwd)


def _relative_path(path: Path, cwd: Path) -> str:
    return path.resolve().relative_to(cwd).as_posix() if path.resolve().is_relative_to(cwd) else path.as_posix()


def _collect_findings(targets: list[tuple[Path, str]], cwd: Path, config: AuditConfig, *, want_metrics: bool) -> tuple[list[Finding], list[FileMetrics] | None]:
    findings: list[Finding] = []
    metrics: list[FileMetrics] = []
    for path, lang in targets:
        rel = _relative_path(path, cwd)
        text = path.read_text(encoding="utf-8", errors="replace")
        helper = lang == "python" and is_helper_file(path)
        file_findings = [f for f in AUDITOR_BY_LANG[lang](rel, text, config) if not (helper and f.kind == "monolithic-file")]
        file_metrics: FileMetrics | None = None
        if config.profile == "audit" or want_metrics:
            q_findings, file_metrics = audit_python_quality(rel, text, is_helper=helper) if lang == "python" else audit_non_python_quality(rel, lang, text)
            if config.profile == "audit":
                file_findings.extend(q_findings)
                file_findings.extend(audit_python_speed(rel, text) if lang == "python" else audit_non_python_speed(rel, lang, text))
        findings.extend(file_findings)
        if want_metrics and file_metrics is not None:
            metrics.append(dataclasses.replace(file_metrics, finding_count=len(file_findings)))
    findings.sort(key=lambda f: (f.path, f.line, f.kind))
    return findings, (metrics if want_metrics else None)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_lines < 1 or args.max_tests < 1:
        print("error: --max-lines and --max-tests must be >= 1", file=sys.stderr)
        return 2
    config = AuditConfig(max_lines=args.max_lines, max_tests=args.max_tests, profile=args.profile, include_helpers=args.include_helpers)
    try:
        resolved_paths, display_root = _resolve_sidecar_targets(args.paths, args.sidecar, Path.cwd().resolve())
        targets = discover_test_files(resolved_paths, set(args.lang) if args.lang else None, include_helpers=args.include_helpers)
    except Exception as exc:
        if isinstance(exc, FileNotFoundError) or type(exc).__name__ == "SidecarError":
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise
    findings, metrics = _collect_findings(targets, display_root, config, want_metrics=args.metrics)
    print(json.dumps(build_json(len(targets), findings, metrics), indent=2) if args.json else format_text(len(targets), findings, metrics))
    return 0 if (args.exit_zero or not findings) else 1


if __name__ == "__main__":
    raise SystemExit(main())
