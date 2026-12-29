#!/usr/bin/env python3
"""Deterministic statistical benchmark runner and git auto-revert harness for perf-hillclimb."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .hillclimb.evaluate import RunConfig, cmd_evaluate
    from .hillclimb.measure import (
        BenchmarkRunError,
        measure_interleaved,
        measure_series,
        validate_counts,
        validate_spec,
    )
    from .hillclimb.state import (
        git_output,
        json_dict,
        json_list,
        read_state,
        resolve_state_path,
        spec_from_state,
        stats_from_dict,
        write_json_atomic,
    )
    from .hillclimb.stats import PerfError, Thresholds, compare_stats, compute_stats
else:
    from hillclimb.evaluate import RunConfig, cmd_evaluate
    from hillclimb.measure import (
        BenchmarkRunError,
        measure_interleaved,
        measure_series,
        validate_counts,
        validate_spec,
    )
    from hillclimb.state import (
        git_output,
        json_dict,
        json_list,
        read_state,
        resolve_state_path,
        spec_from_state,
        stats_from_dict,
        write_json_atomic,
    )
    from hillclimb.stats import PerfError, Thresholds, compare_stats, compute_stats

VALID_DIRECTIONS = frozenset({"lower", "higher"})
VALID_MODES = frozenset({"wall", "regex", "json-key"})


def cmd_baseline(args: argparse.Namespace) -> int:
    validate_counts(args.runs, args.warmup)
    spec = validate_spec(args)
    repo = Path(args.repo).resolve()
    state_path = resolve_state_path(repo, args.state_file)
    try:
        samples = measure_series(repo, args.cmd, spec, args.runs, args.warmup)
    except BenchmarkRunError as exc:
        print(f"error: baseline benchmark failed: {exc}", file=sys.stderr)
        return 1
    stats = compute_stats(samples)
    head_proc = git_output(repo, ["rev-parse", "HEAD"])
    head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else ""

    state: dict[str, object] = {
        "command": args.cmd,
        "runs": args.runs,
        "warmup": args.warmup,
        "metric": {"name": spec.name, "mode": spec.mode, "direction": spec.direction, "regex": spec.regex, "json_key": spec.json_key},
        "git_head": head_sha,
        "initial_baseline": stats.to_dict(),
        "current_baseline": stats.to_dict(),
        "baseline_samples": [round(s, 6) for s in samples],
        "history": [],
    }
    write_json_atomic(state_path, state)
    output: dict[str, object] = {"status": "baseline_recorded", "state_file": state_path.as_posix(), "metric": spec.name, "stats": stats.to_dict()}
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        print(f"Baseline ({spec.name}, n={stats.count}): median={stats.median:.6f} p95={stats.p95:.6f} mad={stats.mad:.6f} (state: {state_path.as_posix()})")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    validate_counts(args.runs, args.warmup)
    spec = validate_spec(args)
    repo = Path(args.repo).resolve()
    thresholds = Thresholds(args.min_improvement_pct, args.noise_multiplier, args.max_p95_regression_pct)
    cfg = RunConfig(repo, spec, args.runs, args.warmup)
    try:
        if args.interleave:
            base_samples, cand_samples = measure_interleaved(cfg, args.baseline_cmd, args.candidate_cmd)
        else:
            base_samples = measure_series(repo, args.baseline_cmd, spec, args.runs, args.warmup)
            cand_samples = measure_series(repo, args.candidate_cmd, spec, args.runs, args.warmup)
    except BenchmarkRunError as exc:
        print(f"error: compare benchmark failed: {exc}", file=sys.stderr)
        return 1

    base_stats = compute_stats(base_samples)
    cand_stats = compute_stats(cand_samples)
    comp = compare_stats(base_stats, cand_stats, spec.direction, thresholds)
    payload: dict[str, object] = {
        "metric": spec.name,
        "direction": spec.direction,
        "baseline": base_stats.to_dict(),
        "candidate": cand_stats.to_dict(),
        "comparison": comp.to_dict(),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        verdict = "WIN" if comp.won else "NO-WIN"
        print(
            f"{verdict} ({spec.name}): baseline median={base_stats.median:.6f} p95={base_stats.p95:.6f} | "
            f"candidate median={cand_stats.median:.6f} p95={cand_stats.p95:.6f} | "
            f"delta={comp.delta:+.6f} ({comp.improvement_pct:+.2f}%) | {comp.reason}"
        )
    return 0 if comp.won else 1


def cmd_report(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    state_path = resolve_state_path(repo, args.state_file)
    state = read_state(state_path)
    if args.json:
        print(json.dumps(state, indent=2))
        return 0
    initial = stats_from_dict(state.get("initial_baseline"))
    current = stats_from_dict(state.get("current_baseline"))
    spec = spec_from_state(state)
    total = compare_stats(initial, current, spec.direction, Thresholds(0.0, 0.0, 100.0))
    rows = json_list(state.get("history", []))
    lines = [
        f"# Perf hillclimb report ({spec.name}, {spec.direction} is better)",
        f"- Initial baseline: median={initial.median:.6f}, p95={initial.p95:.6f}",
        f"- Current best: median={current.median:.6f}, p95={current.p95:.6f} ({total.improvement_pct:+.2f}%)",
        "",
        "| # | Hypothesis | Decision | Candidate median | Improvement | Notes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for idx, raw_item in enumerate(rows, 1):
        try:
            item = json_dict(raw_item, "history entry")
        except PerfError:
            continue
        hyp = str(item.get("hypothesis", ""))
        dec = str(item.get("decision", ""))
        cmed = item.get("candidate_median")
        imp = item.get("improvement_pct")
        note = str(item.get("reason", ""))
        cmed_s = f"{cmed:.6f}" if isinstance(cmed, (int, float)) else "n/a"
        imp_s = f"{imp:+.2f}%" if isinstance(imp, (int, float)) else "n/a"
        lines.append(f"| {idx} | {hyp} | {dec} | {cmed_s} | {imp_s} | {note} |")
    print("\n".join(lines))
    return 0


def _add_metric_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--metric-name", default="wall_seconds", help="Primary metric name (default: wall_seconds)")
    parser.add_argument("--metric-mode", default="wall", choices=sorted(VALID_MODES), help="Metric capture mode")
    parser.add_argument("--metric-regex", default="", help="Regex with numeric capture group when --metric-mode=regex")
    parser.add_argument("--metric-key", default="", help="JSON object key on last stdout line when --metric-mode=json-key")
    parser.add_argument("--direction", default="lower", choices=sorted(VALID_DIRECTIONS), help="Whether lower or higher is better")


def _add_threshold_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--min-improvement-pct", type=float, default=2.0, help="Minimum median improvement percentage to keep (default: 2.0)")
    parser.add_argument("--noise-multiplier", type=float, default=1.0, help="Required gain multiplier over max(baseline MAD, candidate MAD) (default: 1.0)")
    parser.add_argument("--max-p95-regression-pct", type=float, default=5.0, help="Maximum allowed p95 regression percentage (default: 5.0)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Statistical benchmark runner and git auto-revert harness for perf-hillclimb.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="Capture a clean N-run baseline and persist hillclimb state.")
    p_base.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_base.add_argument("--cmd", required=True, help="Shell command to benchmark")
    p_base.add_argument("--runs", type=int, default=5, help="Number of measured runs (default: 5, min: 3)")
    p_base.add_argument("--warmup", type=int, default=1, help="Warmup runs discarded before measuring (default: 1)")
    _add_metric_args(p_base)
    p_base.add_argument("--state-file", help="Override state file path")
    p_base.add_argument("--json", action="store_true", help="Emit JSON output")

    p_eval = sub.add_parser("evaluate", help="Benchmark candidate against baseline, keep winners, auto-revert non-winners.")
    p_eval.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_eval.add_argument("--hypothesis", required=True, help="One-sentence optimization hypothesis")
    p_eval.add_argument("--cmd", help="Override benchmark command (default: baseline command)")
    p_eval.add_argument("--check-cmd", help="Optional correctness check command (e.g. 'just test')")
    p_eval.add_argument("--runs", type=int, help="Override measured runs (default: baseline runs)")
    p_eval.add_argument("--warmup", type=int, help="Override warmup runs (default: baseline warmup)")
    _add_threshold_args(p_eval)
    p_eval.add_argument("--no-revert", action="store_true", help="Report rejection without reverting working tree")
    p_eval.add_argument("--revert-path", action="append", default=[], help="Restrict auto-revert to specific tracked path(s)")
    p_eval.add_argument("--no-promote", action="store_true", help="Do not advance current baseline after a win")
    p_eval.add_argument("--state-file", help="Override state file path")
    p_eval.add_argument("--json", action="store_true", help="Emit JSON output")

    p_cmp = sub.add_parser("compare", help="Run a one-shot N-run A/B comparison of two commands.")
    p_cmp.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_cmp.add_argument("--baseline-cmd", required=True, help="Baseline command")
    p_cmp.add_argument("--candidate-cmd", required=True, help="Candidate command")
    p_cmp.add_argument("--runs", type=int, default=5, help="Measured runs per command (default: 5, min: 3)")
    p_cmp.add_argument("--warmup", type=int, default=1, help="Warmup runs per command (default: 1)")
    p_cmp.add_argument("--interleave", action="store_true", help="Alternate baseline and candidate runs to reduce drift")
    _add_metric_args(p_cmp)
    _add_threshold_args(p_cmp)
    p_cmp.add_argument("--json", action="store_true", help="Emit JSON output")

    p_rep = sub.add_parser("report", help="Print a Markdown or JSON summary table of kept and reverted iterations.")
    p_rep.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_rep.add_argument("--state-file", help="Override state file path")
    p_rep.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "baseline":
            return cmd_baseline(args)
        if args.command == "evaluate":
            return cmd_evaluate(args)
        if args.command == "compare":
            return cmd_compare(args)
        return cmd_report(args)
    except PerfError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
