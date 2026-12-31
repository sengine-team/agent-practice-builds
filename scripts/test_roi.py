#!/usr/bin/env python3
"""On-demand Test ROI companion CLI: timing capture, Pareto probe selection, and 2x2 triage reporting."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import cast

if __package__:
    from .test_roi.model import load_json_object
    from .test_roi.parsers import parse_report_file
    from .test_roi.runners import run_timing
    from .test_roi.triage import build_roi_report, format_roi_markdown, select_probe
else:
    from test_roi.model import load_json_object
    from test_roi.parsers import parse_report_file
    from test_roi.runners import run_timing
    from test_roi.triage import build_roi_report, format_roi_markdown, select_probe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="test_roi", description="Capture test timings, select Pareto mutation probes, and build a 2x2 Test ROI triage report.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_time = sub.add_parser("timing", help="Capture per-test and per-file timings from a runner or existing report.")
    p_time.add_argument("--runner", choices=("pytest", "unittest", "vitest", "jest", "cargo", "bats", "bash"), default="pytest", help="Test runner to invoke when --from-report is omitted")
    p_time.add_argument("--from-report", type=Path, default=None, help="Parse an existing JUnit XML, pytest-json, Vitest/Jest JSON, cargo, or bats report")
    p_time.add_argument("--format", dest="fmt", choices=("auto", "junit", "pytest-json", "vitest", "jest", "cargo", "bats"), default="auto", help="Input report format for --from-report")
    p_time.add_argument("--repo", type=Path, default=Path(), help="Target repository directory (default: .)")
    p_time.add_argument("--cmd", default=None, help="Custom runner command prefix")
    p_time.add_argument("--timeout", type=float, default=600.0, help="Runner timeout in seconds (default: 600)")
    p_time.add_argument("--out", type=Path, default=None, help="Write JSON output to file instead of stdout")
    p_time.add_argument("--text", action="store_true", help="Print human-readable top-file summary instead of JSON")
    p_time.add_argument("extra", nargs="*", help="Extra arguments forwarded to the runner")

    p_sel = sub.add_parser("select-probe", help="Select Pareto top-K slow + top-M smelly files for targeted mutation probing.")
    p_sel.add_argument("--timing", type=Path, default=None, help="Timing JSON from test_roi timing")
    p_sel.add_argument("--audit", type=Path, default=None, help="Audit JSON from audit_tests.py --profile audit --metrics --json")
    p_sel.add_argument("--top-slow", type=int, default=5, help="Number of slowest files to include (default: 5)")
    p_sel.add_argument("--top-smelly", type=int, default=5, help="Number of smelliest files to include (default: 5)")
    p_sel.add_argument("--budget", type=int, default=8, help="Max total files to select (default: 8)")
    p_sel.add_argument("--text", action="store_true", help="Print plain-text target list instead of JSON")

    p_rep = sub.add_parser("report", help="Join timing, static audit, and optional mutation data into Vital Signs + 2x2 Q1-Q4 ROI triage.")
    p_rep.add_argument("--audit", type=Path, default=None, help="Audit JSON from audit_tests.py --profile audit --metrics --json")
    p_rep.add_argument("--timing", type=Path, default=None, help="Timing JSON from test_roi timing")
    p_rep.add_argument("--mutation", type=Path, default=None, help="Optional mutation probe JSON")
    p_rep.add_argument("--slow-threshold", type=float, default=1.0, help="File duration threshold in seconds for slow quadrants (default: 1.0)")
    p_rep.add_argument("--min-kill-rate", type=float, default=0.60, help="Mutation kill-rate threshold below which a file is low-signal (default: 0.60)")
    p_rep.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    return parser


def _cmd_timing(args: argparse.Namespace) -> int:
    report = parse_report_file(args.from_report, fmt=args.fmt) if args.from_report is not None else run_timing(args.runner, args.repo.resolve(), list(args.extra), cmd_override=args.cmd, timeout=args.timeout)
    payload = report.to_dict()
    if args.out is not None:
        args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.text:
        print(f"Runner: {report.runner} | tests={len(report.tests)} | total={report.total_seconds:.3f}s")
        for row in report.by_file[:10]:
            print(f"  {row.total_s:7.3f}s  ({row.test_count:3d} tests, p95={row.p95_s:.3f}s)  {row.file}")
    elif args.out is None:
        print(json.dumps(payload, indent=2))
    return 0


def _cmd_select_probe(args: argparse.Namespace) -> int:
    if args.timing is None and args.audit is None:
        print("error: supply --timing and/or --audit", file=sys.stderr)
        return 2
    timing = load_json_object(args.timing) if args.timing is not None else None
    audit = load_json_object(args.audit) if args.audit is not None else None
    result = select_probe(timing, audit, top_slow=args.top_slow, top_smelly=args.top_smelly, budget=args.budget)
    if args.text:
        for item in cast("list[dict[str, object]]", result["targets"]):
            reasons = ",".join(cast("list[str]", item["reasons"]))
            time_s = f"{item['total_s']}s" if item["total_s"] is not None else "unmeasured"
            print(f"{item['file']} [{reasons}] time={time_s} smells={item['smell_count']}")
    else:
        print(json.dumps(result, indent=2))
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    if args.audit is None and args.timing is None and args.mutation is None:
        print("error: supply at least one of --audit, --timing, or --mutation", file=sys.stderr)
        return 2
    audit = load_json_object(args.audit) if args.audit is not None else None
    timing = load_json_object(args.timing) if args.timing is not None else None
    mutation = load_json_object(args.mutation) if args.mutation is not None else None
    report = build_roi_report(audit, timing, mutation, slow_threshold_s=args.slow_threshold, min_kill_rate=args.min_kill_rate)
    print(json.dumps(report, indent=2) if args.json else format_roi_markdown(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "timing":
            return _cmd_timing(args)
        if args.command == "select-probe":
            return _cmd_select_probe(args)
        return _cmd_report(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
